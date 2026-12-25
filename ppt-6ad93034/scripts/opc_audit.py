"""Reachability, isolated writes and independent workbook checks for native Office charts."""
from collections import defaultdict,Counter
from io import BytesIO
import math,posixpath,zipfile
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from pptx.oxml.ns import qn
from pptx.opc.package import _Relationship
from pptx.opc.packuri import PackURI

def owners(path,pages):
    reach=defaultdict(set)
    with zipfile.ZipFile(path) as z:
        names=set(z.namelist())
        for page,start in pages.items():
            queue=[start.lstrip('/')]
            while queue:
                part=queue.pop()
                if page in reach[part]:continue
                reach[part].add(page)
                folder,base=posixpath.split(part)
                rel=posixpath.join(folder,'_rels',base+'.rels')
                if rel not in names:continue
                reach[rel].add(page)
                for r in ET.fromstring(z.read(rel)):
                    if r.get('TargetMode')=='External':continue
                    # Slide jumps are references, not ownership. Include slide->notes, not notes->slide.
                    if r.get('Type','').rsplit('/',1)[-1] in ('slide','hyperlink'):continue
                    dest=unquote(r.get('Target','').split('#')[0])
                    if dest:queue.append(posixpath.normpath(posixpath.join(folder,dest)).lstrip('/'))
    return reach

def changed_owners(before,after,ap,bp,changed):
    a,b=owners(before,ap),owners(after,bp)
    return {k:sorted(a[k]|b[k]) for k in changed if a[k] or b[k]}

def ensure_private(sl,shape):
    pkg=sl.part.package
    ch=shape.chart_part
    parts=list(pkg.iter_parts())
    incoming=Counter(r.target_part for p in parts for r in p.rels.values() if not r.is_external)
    node=shape._element.find('.//'+qn('c:chart'))
    rid=node.get(qn('r:id'))
    uses=sum(el.get(qn('r:id'))==rid for el in sl._element.iter(qn('c:chart')))
    refs=[r for r in ch.rels.values() if r.reltype.endswith('/package')]
    if len(refs)!=1 or refs[0].is_external:raise ValueError('Chart needs a single local embedded workbook')
    book=refs[0].target_part
    if incoming[ch]<2 and uses<2 and incoming[book]<2:return
    occupied={str(p.partname) for p in parts}
    def clone(p):
        root,ext=posixpath.splitext(str(p.partname))
        i=1
        while root+'-private'+str(i)+ext in occupied:i+=1
        return type(p).load(PackURI(root+'-private'+str(i)+ext),p.content_type,pkg,p.blob)
    private=clone(ch)
    if len(book.rels):raise ValueError('Workbook with additional package dependencies requires review')
    for r in ch.rels.values():
        target=clone(book) if r is refs[0] else (r.target_ref if r.is_external else r.target_part)
        private.rels._rels[r.rId]=_Relationship(private.partname.baseURI,r.rId,r.reltype,r._target_mode,target)
    new=sl.part.relate_to(private,sl.part.rels[rid].reltype)
    node.set(qn('r:id'),new)
    if uses==1:sl.part.drop_rel(rid)
    if shape.chart_part is not private:raise ValueError('Chart fork did not bind')

def check_chart(chart):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import range_boundaries
    books=[r for r in chart.rels.values() if r.reltype.endswith('/package') and not r.is_external]
    if len(books)!=1:raise ValueError('No unique embedded worksheet')
    book=load_workbook(BytesIO(books[0].target_part.blob),read_only=True,data_only=True)
    seen=0
    try:
        tree=ET.fromstring(chart.blob)
        for ser in tree.iter(qn('c:ser')):
            for ref in ser.iter():
                kind=ref.tag.split('}')[-1]
                if kind not in ('numRef','strRef'):continue
                num=kind=='numRef'
                formula=ref.findtext(qn('c:f')) or ''
                sheet,sep,addr=formula.rpartition('!')
                if not sep:raise ValueError('Missing worksheet range')
                sheet=sheet.strip("'").replace("''","'")
                c1,r1,c2,r2=range_boundaries(addr.replace('$',''))
                if not all([c1,r1,c2,r2]) or (c2!=c1 and r2!=r1) or max(c2-c1,r2-r1)>100000:raise ValueError('Review chart range '+formula)
                cache=ref.find(qn('c:numCache' if num else 'c:strCache'))
                if cache is None:raise ValueError('No chart cache '+formula)
                n=(c2-c1+1)*(r2-r1+1)
                if int(cache.find(qn('c:ptCount')).get('val'))!=n:raise ValueError('Chart count mismatch '+formula)
                pts=cache.findall(qn('c:pt'))
                values={int(p.get('idx')):p.findtext(qn('c:v')) for p in pts}
                if len(values)!=len(pts) or not set(values)<=set(range(n)):raise ValueError('Chart index mismatch')
                raw=[v for row in book[sheet].iter_rows(min_row=r1,max_row=r2,min_col=c1,max_col=c2,values_only=True) for v in row]
                if len(raw)!=n:raise ValueError('Incomplete worksheet '+formula)
                for i,x in enumerate(raw):
                    y=values.get(i)
                    ok=(x is None and y in (None,''))
                    if x is not None and y is not None:
                        ok=(type(x) in (int,float) and math.isfinite(x) and math.isclose(float(y),x,abs_tol=0,rel_tol=1e-12)) if num else str(x)==y
                    if not ok:raise ValueError('Workbook/cache mismatch '+formula+' at item '+str(i+1))
                    seen+=1
        if not seen:raise ValueError('No comparable native chart ranges')
        return seen
    finally:book.close()

def audit_workbooks(p,pages):
    output={}
    for i,slide in enumerate(p.slides,1):
        for r in slide.part.rels.values():
            if r.is_external or not r.reltype.endswith('/chart'):continue
            try:check_chart(r.target_part)
            except Exception as ex:output.setdefault(pages[i],[]).append(str(ex))
    return output
