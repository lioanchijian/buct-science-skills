"""Resolve text direction through actual placeholders and confirm the matched PDF glyphs."""
from pptx.oxml.ns import qn
H='horizontal'
V='vertical'


def direction(shape):
    """Respect local overrides before layout and master. Never infer direction from a layout name."""
    seen=set()
    node=shape
    rotate=0
    mode=None
    for _ in range(4):
        if node is None or node._element in seen:break
        element=node._element
        seen.add(element)
        body=element.find(qn('p:txBody')+'/'+qn('a:bodyPr'))
        ph=element.find('.//'+qn('p:ph'))
        xfrm=element.find(qn('p:spPr')+'/'+qn('a:xfrm'))
        if xfrm is not None and xfrm.get('rot') is not None:
            rotate+=int(xfrm.get('rot'))
        if body is not None:
            rotate+=int(body.get('rot',0))
            mode=body.get('vert')
        if mode is None and ph is not None and ph.get('orient')=='vert':mode='vert'
        if mode is not None:break
        node=getattr(node,'_base_placeholder',None)
    if mode in ('vert','vert270','eaVert','mongolianVert','wordArtVert','wordArtVertRtl'):axis=V
    elif mode in (None,'horz'):axis=H
    else:return 'unknown'
    angle=(rotate/60000)%360
    if min(angle,360-angle)<.05:return axis
    if abs(angle-90)<.05 or abs(angle-270)<.05:return V if axis==H else 'unknown'
    return 'unknown'


def requested_direction(case,plan=None):
    from order_check import orders
    rows=[v for _,v in orders(case)] if case else []
    rows.extend(v['output_contract'] for v in list(rows) if isinstance(v.get('output_contract'),dict))
    if plan:rows.append(plan)
    values=[r['text_direction'] for r in rows if 'text_direction' in r]
    if not values:return None
    if any(v not in (H,V) or v!=values[0] for v in values):
        raise ValueError('Conflicting or unknown text direction. Confirm horizontal or vertical.')
    return values[0]


def page_direction(global_value,page):
    value=page.get('text_direction',global_value)
    if (value is not None and value not in (H,V)) or (global_value and value!=global_value):
        raise ValueError('Conflicting text direction on page '+str(page.get('page')))
    return value


def printed(pdf,deck,preview,plan,case=None):
    """Check only title and body placeholders. Rotated chart axes are not body copy."""
    from glyph_regions import glyph_stream
    from pdf_api import fitz
    default=requested_direction(case,plan)
    results=[]
    with fitz.open(pdf) as doc:
        if len(doc)!=len(deck.slides) or len(plan['pages'])!=len(doc):raise ValueError('Direction review needs every page')
        for i,slide in enumerate(deck.slides):
            required=page_direction(default,plan['pages'][i])
            checks=preview['pages'][i]['object_checks']
            stream=glyph_stream(doc[i])
            evidence=[]
            for s in slide.shapes:
                if not (s.is_placeholder and s.has_text_frame and s.text.strip()):continue
                idx=s.placeholder_format.idx
                layout=next((x for x in slide.slide_layout.placeholders if x.placeholder_format.idx==idx),None)
                wanted=required or direction(layout if layout is not None else s)
                observed={}
                for c in checks:
                    if c.get('role')!='text' or c.get('path')!=[s.shape_id] or not c.get('found'):continue
                    for key in c.get('glyph_ids',[]):
                        if not 0<=key<len(stream):raise ValueError('Invalid glyph reference in direction check')
                        _,_,_,_,line,vector,_=stream[key]
                        x,y=vector
                        orient=H if x>.995 and abs(y)<.04 else V if abs(y)>.995 and abs(x)<.04 else 'other'
                        observed[line]=orient
                matched=bool(observed) and wanted in (H,V) and all(a==wanted for a in observed.values())
                evidence.append(dict(id=s.shape_id,slot=idx,expected=wanted,lines=len(observed),
                                     observed=sorted(set(observed.values())),matched=matched))
            results.append(dict(page=i+1,objects=evidence,issues=sum(not a['matched'] for a in evidence)))
    return results
