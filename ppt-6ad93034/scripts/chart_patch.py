"""Edit literal chart points without rebuilding their measurement workbook."""
from io import BytesIO
from decimal import Decimal
from zipfile import ZipFile
from pptx.oxml.ns import qn
from lxml import etree as ET
import hashlib,math
from chart_data import xml,need,check_chart,cell_id,range_ids,MAIN,REL
from urllib.parse import unquote
from pathlib import PurePosixPath


def point(before,op):
    """Resolve one unambiguous series and category using raw workbook values."""
    names=[s['name'] for s in before['series']]
    cats=before.get('categories',[])
    series,category=op.get('series'),op.get('category')
    need(isinstance(series,str) and series and len(names)==len(set(names)) and series in names,
         'Point needs one distinct series name')
    need(isinstance(category,str) and category and cats.count(category)==1,'Point category must be unique')
    need(all(type(op[k]) in (int,float) and math.isfinite(op[k]) for k in ('before','after')),
         'Point values must be finite raw numbers')
    data={s['name']:list(s['values']) for s in before['series']}
    j=cats.index(category)
    need(data[series][j]==op['before'] and op['before']!=op['after'],'Old point differs or value unchanged')
    data[series][j]=op['after']
    return dict(categories=list(cats),series=data)


def label_path(wb,sheet):
    root=xml(wb.read('xl/workbook.xml'))
    ids=[item.get(REL+'id') for item in root.findall(MAIN+'sheets/'+MAIN+'sheet') if item.get('name')==sheet]
    need(len(ids)==1 and ids[0],'Unknown worksheet')
    links=[a for a in xml(wb.read('xl/_rels/workbook.xml.rels')) if a.get('Id')==ids[0]]
    need(len(links)==1 and links[0].get('Type','').endswith('/worksheet') and
         links[0].get('TargetMode','Internal')=='Internal','Unknown sheet relationship')
    name=unquote(links[0].get('Target',''))
    path=PurePosixPath(name.lstrip('/') if name.startswith('/') else 'xl/'+name)
    need('..' not in path.parts and str(path).startswith('xl/worksheets/'),'Nonlocal sheet')
    return str(path)


def clean_sheet(book):
    names=book.namelist()
    need(not any(n.startswith(('_xmlsignatures/','xl/externalLinks/','xl/pivotCache/','xl/tables/','xl/vba')) or
                 n in ('xl/calcChain.xml','xl/connections.xml') for n in names),
         'Workbook links, signatures or calculated data need review')
    for name in names:
        if name.startswith('xl/worksheets/') and name.endswith('.xml'):
            sheet=xml(book.read(name))
            need(next(sheet.iter(MAIN+'f'),None) is None,'Workbook formula may need recalculation')
            need(sheet.find(MAIN+'sheetProtection') is None,'Protected worksheet requires review')


def references(chart):
    used={}
    for ref in chart._element.iter(qn('c:f')):
        name,coords=range_ids(ref.text or '')
        for rc in coords:used[name,rc]=used.get((name,rc),0)+1
    return used


def workbook(part):
    return next(r.target_part for r in part.rels.values() if r.reltype.endswith('/package'))


def validate_rebuild(part):
    """A structural replacement is allowed only for a plain chart data sheet."""
    check_chart(part)
    used=references(part.chart)
    with ZipFile(BytesIO(workbook(part).blob)) as book:
        clean_sheet(book)
        sheets=list(xml(book.read('xl/workbook.xml')).findall(MAIN+'sheets/'+MAIN+'sheet'))
        need(len(sheets)==1 and not any(n.startswith(('xl/comments','xl/drawings/','xl/threadedComments/'))
                                      for n in book.namelist()),'Rebuild would discard workbook annotations or worksheets')
        tab=sheets[0].get('name')
        doc=xml(book.read(label_path(book,tab)))
        for cell in doc.iter(MAIN+'c'):
            if cell.find(MAIN+'v') is not None or cell.find(MAIN+'is') is not None:
                need((tab,cell_id(cell.get('r'))) in used,'Rebuild would discard another observation')


def patch_values(part,before,target):
    """Return a cell ledger; refusals propagate to edit.py's per-operation rollback."""
    check_chart(part)
    chart=part.chart
    used=references(chart)
    change={}
    points=[]
    for series,old in zip(chart.series,before['series']):
        name=old['name']
        need(series.name==name,'Chart series order changed')
        values=target['series'][name]
        nodes=series._ser.findall(qn('c:val')+'/'+qn('c:numRef'))
        need(len(nodes)==1,'Use a single numeric source for each series')
        sheet,coords=range_ids(nodes[0].findtext(qn('c:f')) or '')
        need(len(values)==len(coords)==len(old['values']),'Point and worksheet counts differ')
        cached={int(e.get('idx')):e.find(qn('c:v')) for e in nodes[0].findall(qn('c:numCache')+'/'+qn('c:pt'))}
        for j,(a,b) in enumerate(zip(old['values'],values)):
            if a==b:continue
            coord=coords[j]
            need(a is not None and b is not None and j in cached,'Adding or removing missing data needs explicit review')
            need(used.get((sheet,coord))==1,'Cell also drives another chart field')
            need(Decimal(cached[j].text)==Decimal(str(a)),'Cached value exceeds supported precision')
            need(math.isfinite(float(b)) and Decimal(str(float(b)))==Decimal(str(b)),'Loss of numeric precision')
            change.setdefault(sheet,{})[coord]=(str(a),str(b),name,str(before['categories'][j]))
            points.append((cached[j],str(b)))
    need(points,'No numeric changes requested')
    valuepart=workbook(part)
    saved=valuepart.blob
    buf=BytesIO()
    ledger=[]
    with ZipFile(BytesIO(saved)) as book,ZipFile(buf,'w') as edited:
        clean_sheet(book)
        changed={}
        for sheet,updates in change.items():
            path=label_path(book,sheet)
            need(path not in changed,'Aliased worksheet paths')
            doc=xml(book.read(path))
            for cell in doc.iter(MAIN+'c'):
                key=cell_id(cell.get('r'))
                if key not in updates:continue
                a,b,series,category=updates.pop(key)
                val=cell.find(MAIN+'v')
                need(cell.get('t','n')=='n' and val is not None and Decimal(val.text)==Decimal(a),
                     'Worksheet target is not the verified old number')
                ledger.append(dict(sheet=sheet,cell=cell.get('r'),series=series,category=category,before=a,after=b))
                val.text=b
            need(not updates,'Missing worksheet cell')
            changed[path]=ET.tostring(doc,encoding='UTF-8',xml_declaration=True,standalone=True)
        edited.comment=book.comment
        for item in book.infolist():
            content=changed[item.filename] if item.filename in changed else book.read(item)
            edited.writestr(item,content)
    output=buf.getvalue()
    valuepart.blob=output
    for node,value in points:node.text=value
    check_chart(part)
    return dict(updates=ledger,source_sha256=hashlib.sha256(saved).hexdigest(),
                result_sha256=hashlib.sha256(output).hexdigest())
