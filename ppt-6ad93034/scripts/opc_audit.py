"""Reachability, isolated writes and independent workbook checks for native Office charts."""
from collections import defaultdict,Counter
import posixpath,zipfile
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

from chart_data import check_chart

def audit_workbooks(p,pages):
    output={}
    for i,slide in enumerate(p.slides,1):
        for r in slide.part.rels.values():
            if r.is_external or not r.reltype.endswith('/chart'):continue
            try:check_chart(r.target_part)
            except Exception as ex:output.setdefault(pages[i],[]).append(str(ex))
    return output
