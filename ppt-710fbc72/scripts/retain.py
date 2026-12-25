"""Transfer editable primitives and supported self-contained chart subgraphs."""
from copy import deepcopy
from pathlib import Path
import hashlib,posixpath
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.opc.package import _Relationship
from pptx.opc.packuri import PackURI
from lxml import etree as ET
REL='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'

def graph_hash(part):
    seen=set()
    def visit(p):
        if p in seen:return b'already visited'
        seen.add(p)
        code=hashlib.sha256(p.blob)
        for rel in sorted(p.rels.values(),key=lambda r:r.rId):
            if rel.is_external:raise ValueError('External chart dependency needs a reviewed replacement')
            code.update(rel.rId.encode()+rel.reltype.encode()+visit(rel.target_part))
        return code.digest()
    return visit(part).hex()

def transfer(sl,spec,rect):
    path=Path(spec['path'])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=spec['sha256']:raise ValueError('Native source changed')
    doc=Presentation(path)
    pg=doc.slides[spec['page']-1]
    shape=next(s for s in pg.shapes if s.shape_id==spec['id'])
    if shape._element.tag not in {qn(k) for k in ('p:sp','p:cxnSp','p:graphicFrame')}:raise ValueError('Unsupported native shape')
    if shape._element.tag==qn('p:graphicFrame') and not shape.has_chart:raise ValueError('Unsupported native frame')
    elem=deepcopy(shape._element)
    elem.find('.//'+qn('p:cNvPr')).set('id',str(sl.shapes._next_shape_id))
    for ph in elem.findall('.//'+qn('p:ph')):ph.getparent().remove(ph)
    package=sl.part.package
    taken={str(p.partname) for p in package.iter_parts()}
    clones={}
    def copy_part(p):
        if p in clones:return clones[p]
        name=str(p.partname)
        if not name.startswith(('/ppt/charts/','/ppt/embeddings/','/ppt/media/','/ppt/theme/')) or name.lower().endswith(('.bin','.xlsm')):
            raise ValueError('Review native dependency '+name)
        stem,ext=posixpath.splitext(name)
        i=0
        while name in taken:
            i+=1;name=stem+'-copy'+str(i)+ext
        taken.add(name)
        new=type(p).load(PackURI(name),p.content_type,package,p.blob)
        clones[p]=new
        for r in p.rels.values():
            if r.is_external:raise ValueError('Linked content needs review')
            new.rels._rels[r.rId]=_Relationship(new.partname.baseURI,r.rId,r.reltype,r._target_mode,copy_part(r.target_part))
        return new
    for node in elem.iter():
        for k,v in list(node.attrib.items()):
            if not k.startswith(REL):continue
            rel=pg.part.rels[v]
            if rel.is_external or not rel.reltype.endswith('/chart'):raise ValueError('Unsupported native relationship')
            node.set(k,sl.part.relate_to(copy_part(rel.target_part),rel.reltype))
    sl.shapes._spTree.insert_element_before(elem,'p:extLst')
    new=sl.shapes[-1]
    new.left,new.top,new.width,new.height=rect
    return new
