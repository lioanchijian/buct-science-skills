"""Read back template and output parts. Keep declarations distinct from observed PDF properties."""
import collections.abc
from collections import Counter
from pathlib import Path
from lxml import etree as ET
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn


def theme_of(master,cache):
    try:
        part=master.part.part_related_by(RT.THEME)
    except (KeyError,ValueError):
        return None
    key=str(part.partname)
    if key in cache:
        return key
    root=ET.fromstring(part.blob)
    fonts={}
    for level in ('majorFont','minorFont'):
        group=root.find('.//'+qn('a:'+level))
        if group is None: continue
        fonts[level]={n.get('script') or n.tag.split('}')[-1]:n.get('typeface') for n in group
                      if n.get('typeface') and n.get('script') in (None,'Hans','Hant')}
    colors={}
    for group in root.iter(qn('a:clrScheme')):
        for swatch in group:
            if len(swatch):
                colors[swatch.tag.split('}')[-1]]=swatch[0].get('lastClr',swatch[0].get('val'))
    cache[key]=dict(fonts=fonts,colors=colors)
    return key


def rect(s):
    return [round(v/12700,2) if v is not None else None for v in (s.left,s.top,s.width,s.height)]


def geometry(slide,layout):
    slots={s.placeholder_format.idx:s for s in layout.placeholders}
    items=[]
    for obj in slide.shapes:
        idx=obj.placeholder_format.idx if obj.is_placeholder else None
        box=rect(obj)
        base=rect(slots[idx]) if idx in slots else None
        delta=None
        if base and None not in base+box:
            delta=[round(x-y,2) for x,y in zip(box,base)]
        placement=('independent' if idx is None else 'slot_unknown' if delta is None else
                   'slot_bounds' if max(map(abs,delta))<=0.1 else 'resized')
        fonts=sorted({n.get('typeface') for n in obj._element.iter() if n.get('typeface')})
        colors=sorted({n.get('val') for n in obj._element.iter(qn('a:srgbClr')) if n.get('val')})
        sizes=sorted({int(n.get('sz'))/100 for n in obj._element.iter()
                      if n.tag in (qn('a:rPr'),qn('a:defRPr')) and n.get('sz')})
        data=dict(id=obj.shape_id,slot=idx,template_pt=base,actual_pt=box,placement=placement)
        if delta and any(delta): data['delta_pt']=delta
        if fonts: data['font_overrides']=fonts
        if colors: data['rgb_overrides']=colors
        if sizes: data['size_overrides_pt']=sizes
        if obj._element.tag==qn('p:pic'): data['type']='picture'
        elif obj.has_table: data['type']='table'
        elif obj.has_chart: data['type']='chart'
        elif obj.has_text_frame: data['type']='text'
        else: data['type']='other'
        if data['type']=='picture' and base and None not in base+box and min(base[2:])>0:
            data['slot_area_fraction']=round(box[2]*box[3]/(base[2]*base[3]),4)
        items.append(data)
    return items


def summary(plan,pages,audit,folder):
    import json
    p=Presentation(str(folder/'presentation.pptx'))
    source=Presentation(str(plan.get('template') or plan['start']))
    templates=[l for m in source.slide_masters for l in m.slide_layouts]
    styles=[]
    if 'styles.json' in audit['evidence_sha256']:
        styles=json.loads((folder/'styles.json').read_text(encoding='utf8'))['pages']
    if len(p.slides)!=len(pages) or styles and len(styles)!=len(pages):
        raise ValueError('Inconsistent slide inventory')
    preview=audit['preview']
    themes,target_themes={},{}
    results=[]
    offset=0
    for i,(sl,pg,req) in enumerate(zip(p.slides,pages,plan['pages']),1):
        layout=sl.slide_layout
        target=source.slides[pg.get('original_page',i)-1].slide_layout if 'edits' in pg else templates[req['layout']]
        actual_layout=str(layout.part.partname)
        actual_master=str(layout.slide_master.part.partname)
        if (pg['layout'],pg['master'])!=(actual_layout,actual_master):
            raise ValueError('Mismatched layout inventory on page '+str(i))
        desired_layout=str(target.part.partname)
        desired_master=str(target.slide_master.part.partname)
        th=theme_of(layout.slide_master,themes)
        expected=theme_of(target.slide_master,target_themes)
        equivalent=bool(th and expected and themes[th]==target_themes[expected])
        target_frame=geometry(sl,target)
        observed=preview.get('pages',[])
        render={'state':preview['state']}
        if len(observed)>=i:
            render.update({k:v for k,v in observed[i-1].items() if k in
                           ('png','fonts','min_pt','images','ink_rgb','missing_text_candidates','page_pt','legibility')})
        refs=[{k:src[k] for k in ('file','page','loc','supports','quote_check','location_check') if k in src}
              for src in pg['sources']]
        issues=list(pg.get('issues',[]))+list(pg.get('geometry',[]))
        for item in target_frame:
            if item.get('slot_area_fraction',1)<0.4:
                issues.append({'id':item['id'],'review':'Low image coverage. Inspect labels at full size. Consider a wider or taller slot without stretching or cropping.'})
        if not equivalent: issues.append('Verify slide theme and script-specific fonts')
        if (actual_layout,actual_master)!=(desired_layout,desired_master): issues.append('Check template mapping')
        if styles:
            if styles[i-1]['page']!=i: raise ValueError('Wrong style record')
            for check in styles[i-1]['shapes']:
                if check.get('alerts'): issues.append({'id':check['id'],'alerts':check['alerts']})
        if render['state']!='exported' or render.get('missing_text_candidates'):
            issues.append('Check PDF against slide')
        for label,values in render.get('legibility',{}).items():
            if label=='verified_ink_paper' and isinstance(values,list) and all(
                    isinstance(v,dict) and v.get('threshold') in (3,4.5) and
                    isinstance(v.get('worst_ratio'),(int,float)) and v['threshold']<=v['worst_ratio']<=21 and
                    v.get('ink_pixels',0)>=3 and v.get('background_pixels',0)>0 and
                    v.get('paint_rgb') and v.get('ink_pt') for v in values):
                continue
            if label=='verified_backdrops' and all(v['worst_ratio']>=v['threshold'] for v in values):
                continue
            if label!='checked' and values:
                issues.append(dict(review=label,count=len(values) if isinstance(values,list) else values))
        rejected=[e for e in audit.get('rejected',[]) if e['page']==i]
        proof=dict(page=i,role=pg['role'],claim=pg['claim'],source_refs=refs,
                   talk={'start_s':offset,'end_s':offset+pg['seconds'],'notes_present':bool(pg.get('notes','').strip())},
                   template=dict(requested_layout=desired_layout,actual_layout=actual_layout,master=actual_master,
                                 requested_master=desired_master,theme=th,requested_theme=expected,
                                 theme_palette_and_fonts_match=equivalent,objects=target_frame),
                   render=render,review=issues,uncertainty=pg.get('uncertainty',[]),
                   number_checks=dict(Counter(r['state'] for r in pg.get('number_review',[]))))
        if req.get('old_pages'): proof['source_pages']=req['old_pages']
        if req.get('reason'): proof['page_reason']=req['reason']
        if req.get('blocks'):
            proof['placements']=[{k:b[k] for k in ('from','slot','box','abs_pt','caption','reason') if k in b}
                                 for b in req['blocks']]
        if 'edits' in pg:
            if 'original_page' in pg:proof['source_pages']=[pg['original_page']]
            proof['changes']=[{k:r[k] for k in ('id','op','why')} for r in pg['edits']]
            proof['rejected']=rejected
            proof['changed_xml']=i in audit['fidelity']['changed_slides']
            proof['changed_notes_xml']=i in audit['fidelity']['changed_notes_slides']
        if plan.get('sparse') and len(plan.get('reviewed_pages',[]))!=len(pages):
            proof['talk'].update(start_s=None,end_s=None,seconds=pg['seconds'] if i in plan['reviewed_pages'] else None)
        results.append(proof)
        offset+=pg['seconds']
    if plan.get('sparse') and len(plan.get('reviewed_pages',[]))!=len(pages):offset=None
    return dict(slides=results,themes=themes,target_themes=target_themes,total_s=offset,
                review_required=True,details='pages.json',scope='Theme declarations and measured objects, not full font resolution')


def project(value,schema):
    """For explicitly closed schemas, keep declared keys only. Never infer a scientific judgment."""
    if not isinstance(schema,dict): return value
    if isinstance(value,list) and isinstance(schema.get('items'),dict):
        return [project(v,schema['items']) for v in value]
    if not isinstance(value,dict) or not isinstance(schema.get('properties'),dict): return value
    fields=schema['properties']
    closed=schema.get('additionalProperties') is False and 'patternProperties' not in schema
    return {k:project(v,fields.get(k)) for k,v in value.items() if not closed or k in fields}
