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

def graph_hash(part,root_blob=None):
    seen=set()
    def visit(p):
        if p in seen:return b'already visited'
        seen.add(p)
        code=hashlib.sha256(root_blob if p is part and root_blob is not None else p.blob)
        for rel in sorted(p.rels.values(),key=lambda r:r.rId):
            if rel.is_external:raise ValueError('External chart dependency needs a reviewed replacement')
            code.update(rel.rId.encode()+rel.reltype.encode()+visit(rel.target_part))
        return code.digest()
    return visit(part).hex()


POSITIONS={'INSIDE_BASE':'inBase','INSIDE_END':'inEnd','CENTER':'ctr','OUTSIDE_END':'outEnd'}


def position_node(root):
    # Only plot-wide labels on a single series. Never flatten overrides or
    # recreate the chart from its data, which would drop the native trendline.
    area=root.find(qn('c:chart')+'/'+qn('c:plotArea'))
    charts=[] if area is None else [c for c in area if ET.QName(c).localname.endswith('Chart')]
    if len(charts)!=1 or charts[0].tag!=qn('c:barChart'):
        raise ValueError('One native column chart required')
    plot=charts[0]
    if (plot.find(qn('c:barDir')) is None or plot.find(qn('c:barDir')).get('val')!='col'
            or plot.find(qn('c:grouping')) is None or plot.find(qn('c:grouping')).get('val')!='clustered'
            or len(plot.findall(qn('c:ser')))!=1):
        raise ValueError('Only single-series clustered columns support native label moves')
    labels=plot.find(qn('c:dLbls'))
    if (labels is None or len(list(root.iter(qn('c:dLbls'))))!=1 or labels.find(qn('c:dLbl')) is not None
            or len(list(root.iter(qn('c:dLblPos'))))!=1 or labels.find(qn('c:dLblPos')) is None
            or labels.find(qn('c:showVal')) is None or labels.find(qn('c:showVal')).get('val') not in ('1','true')):
        raise ValueError('Explicit value labels without individual overrides required')
    for key in ('showCatName','showSerName','showLegendKey','showPercent','showBubbleSize'):
        flag=labels.find(qn('c:'+key))
        if flag is not None and flag.get('val') not in ('0','false'):
            raise ValueError('Composite labels require manual positioning')
    return labels.find(qn('c:dLblPos'))


EQUATION={'upper_left':(.045,.035),'upper_right':(.36,.035)}


def set_equation(root,corner):
    """Change only the position of an existing automatic, editable linear fit."""
    position_node(root)
    found=list(root.iter(qn('c:trendline')))
    if len(found)!=1 or not isinstance(corner,str) or corner not in EQUATION:
        raise ValueError('Choose a supported corner on a single trendline')
    tr=found[0]
    def value(key):
        el=tr.find(qn('c:'+key))
        return el.get('val','1') if el is not None else None
    if (value('trendlineType')!='linear' or any(value(k) not in ('true','1') for k in ('dispEq','dispRSqr'))
            or tr.find(qn('c:intercept')) is not None or tr.find(qn('c:trendlineLbl')) is not None
            or tr.find(qn('c:extLst')) is not None or root.find('.//'+qn('c:manualLayout')) is not None):
        raise ValueError('Cannot reposition a hidden, custom or pre-positioned trendline label')
    label=ET.SubElement(tr,qn('c:trendlineLbl'))
    layout=ET.SubElement(ET.SubElement(label,qn('c:layout')),qn('c:manualLayout'))
    x,y=EQUATION[corner]
    for k,v in [('xMode','edge'),('yMode','edge'),('x',x),('y',y)]:
        ET.SubElement(layout,qn('c:'+k),val=str(v))


def equation_corner(xml):
    """Accept this precise layout only. Other manual placements still need review."""
    layouts=list(xml.iter(qn('c:manualLayout')))
    if len(layouts)!=1:return None
    node=layouts[0]
    for key in ['layout','trendlineLbl','trendline']:
        node=node.getparent()
        if node is None or node.tag!=qn('c:'+key):return None
        if key!='trendline' and len(node)!=1:return None
    if len(list(xml.iter(qn('c:trendline'))))!=1:return None
    for name,(x,y) in EQUATION.items():
        fields=[('xMode','edge'),('yMode','edge'),('x',str(x)),('y',str(y))]
        if len(layouts[0])==4 and all(e.tag==qn('c:'+k) and dict(e.attrib)=={'val':v}
                and not len(e) for e,(k,v) in zip(layouts[0],fields)):
            return name
    return None


def chart_policy(part,block,permitted=False):
    if 'equation_corner' not in block:return value_policy(part,block)
    if (permitted is not True or block.get('retain_native') is not True or
            not isinstance(block.get('equation_reason'),str) or not block['equation_reason'].strip()):
        raise ValueError('Equation placement requires separate work-order permission and justification')
    spec=value_policy(part,block)
    spec['original_chart_digest']=graph_hash(part)
    root=deepcopy(part._element)
    if 'label_move' in spec:position_node(root).set('val',spec['label_move']['after'])
    set_equation(root,block['equation_corner'])
    from pptx.opc.oxml import serialize_part_xml
    spec['chart_digest']=graph_hash(part,serialize_part_xml(root))
    spec['equation_move']=dict(corner=block['equation_corner'],reason=block['equation_reason'])
    return spec


def value_policy(part,block):
    original=graph_hash(part)
    if 'label_position' not in block and block.get('allow_label_move',False) is False:
        return dict(chart_digest=original)
    if block.get('allow_label_move') is not True or not isinstance(block.get('reason'),str) or not block['reason'].strip():
        raise ValueError('A native label move needs authorization and a reason')
    choice=block.get('label_position')
    if not isinstance(choice,str) or choice not in POSITIONS:
        raise ValueError('Choose a supported native label position')
    from pptx.opc.oxml import serialize_part_xml
    root=deepcopy(part._element)
    node=position_node(root)
    before=node.get('val')
    if before not in POSITIONS.values():raise ValueError('Unknown initial data-label position')
    node.set('val',POSITIONS[choice])
    return dict(original_chart_digest=original,chart_digest=graph_hash(part,serialize_part_xml(root)),
                label_move=dict(before=before,after=POSITIONS[choice],reason=block['reason']))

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
    if 'label_move' in spec or 'equation_move' in spec:
        if not new.has_chart or graph_hash(new.chart_part)!=spec['original_chart_digest']:
            raise ValueError('Unexpected source graph before positioning')
        if 'label_move' in spec:
            node=position_node(new.chart_part._element)
            move=spec['label_move']
            if node.get('val')!=move['before'] or move['after'] not in POSITIONS.values():
                raise ValueError('Label plan conflicts with the original')
            node.set('val',move['after'])
        if 'equation_move' in spec:set_equation(new.chart_part._element,spec['equation_move']['corner'])
        if graph_hash(new.chart_part)!=spec['chart_digest']:
            raise ValueError('Unexpected change outside native label position')
    return new
