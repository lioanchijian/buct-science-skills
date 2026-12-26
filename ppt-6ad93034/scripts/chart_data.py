"""Compare every cached series, category and label with its embedded XLSX cells.

Only local, single-area chart references to literal cells are evidence. This
reader deliberately does not evaluate spreadsheet formulas or external links.
"""
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import unquote
from zipfile import ZipFile,BadZipFile
from pptx.oxml.ns import qn
from lxml import etree as ET
import re,math

MAIN='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def need(ok,why):
    if not ok:raise ValueError(why)


def xml(raw):
    root=ET.fromstring(raw,ET.XMLParser(resolve_entities=False,no_network=True))
    need(not root.getroottree().docinfo.doctype,'Workbook DTD needs review')
    return root


def cell_id(s):
    m=re.fullmatch(r'\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6})',s or '')
    need(m,'Unsupported cell coordinate '+str(s))
    col=0
    for c in m[1].upper():col=26*col+ord(c)-64
    row=int(m[2])
    need(col<=16384 and row<=1048576,'Cell outside worksheet')
    return row,col


def range_ids(f):
    name,sep,addr=f.rpartition('!')
    need(sep and name,'Chart must reference a worksheet')
    if name.startswith("'"):
        need(re.fullmatch(r"'(?:[^']|'')+'",name),'Unpaired worksheet quotes')
        name=name[1:-1].replace("''","'")
    need(not any(k in name for k in '[]:*?/\\'),'Review external or multiple sheets')
    start,colon,end=addr.partition(':')
    r,c=cell_id(start)
    t,d=cell_id(end if colon else start)
    need((r==t or c==d) and 0<=t-r<=100000 and 0<=d-c<=100000,'Unsupported chart range '+f)
    return name,[(i,j) for i in range(r,t+1) for j in range(c,d+1)]


def rich(node):
    need(node is not None,'Missing inline string')
    # Ignore phonetic helpers. Their content is not part of the drawn label.
    return ''.join(k.text or '' for k in node.xpath('./s:t|./s:r/s:t',namespaces={'s':MAIN[1:-1]}))


def cells(book,requested):
    with ZipFile(BytesIO(book)) as z:
        need(len(set(z.namelist()))==len(z.namelist()),'Ambiguous workbook entries')
        need(sum(i.file_size for i in z.infolist())<=96*1024**2,'Large workbook needs separate inspection')
        links={}
        for rel in xml(z.read('xl/_rels/workbook.xml.rels')):
            rid=rel.get('Id')
            need(rid and rid not in links,'Missing or duplicate worksheet relationship')
            kind=rel.get('Type','').rsplit('/',1)[-1]
            path=unquote(rel.get('Target',''))
            if kind not in ('sharedStrings','worksheet'):continue
            part=PurePosixPath(path[1:] if path.startswith('/') else 'xl/'+path)
            need(rel.get('TargetMode','Internal')=='Internal' and '..' not in part.parts and
                 str(part).startswith('xl/'),'External worksheet reference')
            links[rid]=(kind,str(part))
        shared=[target for k,target in links.values() if k=='sharedStrings']
        need(len(shared)<=1,'Ambiguous shared string table')
        strings=[rich(si) for si in xml(z.read(shared[0])).findall(MAIN+'si')] if shared else []
        names={}
        workbook=xml(z.read('xl/workbook.xml'))
        for item in workbook.findall(MAIN+'sheets/'+MAIN+'sheet'):
            name=item.get('name')
            need(name and name not in names,'Ambiguous worksheet names')
            names[name]=item.get(REL+'id')
        values={}
        for name,coords in requested.items():
            rel=links.get(names.get(name))
            need(rel and rel[0]=='worksheet','Missing worksheet '+name)
            result=values[name]={}
            sheet=xml(z.read(rel[1]))
            need(sheet.tag==MAIN+'worksheet','Invalid worksheet')
            for row in sheet.iter(MAIN+'row'):
                for cell in row.findall(MAIN+'c'):
                    key=cell_id(cell.get('r'))
                    if key not in coords:continue
                    label=name+'!'+cell.get('r')
                    need(key not in result and int(row.get('r',key[0]))==key[0],'Duplicate or displaced cell '+label)
                    need(cell.find(MAIN+'f') is None,'Formula requires independent recalculation '+label)
                    kind=cell.get('t','n')
                    vals=cell.findall(MAIN+'v')
                    need(len(vals)<=1,'Duplicate worksheet value '+label)
                    val=vals[0].text if vals else None
                    if kind=='s':
                        need(val and val.isdigit() and int(val)<len(strings),'Invalid shared string '+label)
                        val=strings[int(val)]
                    elif kind=='inlineStr':val=rich(cell.find(MAIN+'is'))
                    elif kind=='n':
                        if val is not None:
                            val=float(val)
                            need(math.isfinite(val),'Non-finite workbook value '+label)
                    elif kind!='str':raise ValueError('Non-literal chart value '+label)
                    result[key]=val
        return values


def compare(chart):
    root=xml(chart.blob)
    refs=root.findall(qn('c:externalData'))
    books=[(k,r) for k,r in chart.rels.items() if r.reltype.endswith('/package')]
    need(len(refs)==len(books)==1 and books[0][0]==refs[0].get(qn('r:id')) and not books[0][1].is_external,
         'No unique local chart workbook')
    ranges=[]
    requested={}
    for series in root.iter(qn('c:ser')):
        count=len(ranges)
        for ref in series.iter():
            if ref.tag in (qn('c:multiLvlStrRef'),qn('c:strLit'),qn('c:numLit')):
                raise ValueError('Literal or hierarchical chart data needs review')
            if ref.tag not in (qn('c:numRef'),qn('c:strRef')):continue
            numeric=ref.tag==qn('c:numRef')
            f=ref.findtext(qn('c:f')) or ''
            name,coords=range_ids(f)
            requested.setdefault(name,set()).update(coords)
            cache=ref.findall(qn('c:numCache' if numeric else 'c:strCache'))
            need(len(cache)==1 and len(ref.findall(qn('c:f')))==1,'Missing or ambiguous chart cache '+f)
            n=len(coords)
            pts=cache[0].findall(qn('c:ptCount'))
            need(len(pts)==1 and int(pts[0].get('val'))==n,'Chart count mismatch '+f)
            values={}
            for pt in cache[0].findall(qn('c:pt')):
                key=int(pt.get('idx'))
                need(0<=key<n and key not in values and len(pt.findall(qn('c:v')))==1,'Chart index/value mismatch '+f)
                values[key]=pt.findtext(qn('c:v'))
            ranges.append((name,coords,values,numeric,f))
        need(any(rec[3] for rec in ranges[count:]),'Series without a numeric range')
    need(ranges,'No comparable native chart ranges')
    book=cells(books[0][1].target_part.blob,requested)
    checked=0
    for name,coords,cache,numeric,f in ranges:
        for i,key in enumerate(coords):
            x=book[name].get(key)
            y=cache.get(i)
            if x is None:ok=y in (None,'')
            elif y is None:ok=False
            elif numeric:ok=isinstance(x,float) and math.isclose(x,float(y),rel_tol=1e-12,abs_tol=0)
            else:ok=(str(int(x)) if isinstance(x,float) and x.is_integer() else str(x))==y
            need(ok,'Workbook/cache mismatch '+f+' at item '+str(i+1))
            checked+=1
    return checked


def check_chart(chart):
    try:return compare(chart)
    except (BadZipFile,KeyError,IndexError,ET.XMLSyntaxError,TypeError,OverflowError,OSError,RuntimeError) as e:
        raise ValueError('Cannot verify embedded chart: '+str(e)) from e


def verify_deck(doc):
    done={}
    for page,slide in enumerate(doc.slides,1):
        for rel in slide.part.rels.values():
            if not rel.reltype.endswith('/chart'):continue
            need(not rel.is_external,'External chart on page '+str(page))
            part=rel.target_part
            key=str(part.partname)
            if key not in done:
                try:done[key]=check_chart(part)
                except ValueError as e:raise ValueError('Check chart on page '+str(page)+': '+str(e)) from e
    return done
