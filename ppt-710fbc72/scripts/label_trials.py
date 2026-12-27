"""Bounded trial of expressly authorized native label positions after a printed collision."""
from copy import deepcopy
import time
from pptx import Presentation
from lxml import etree as ET
from retain import position_node,POSITIONS,graph_hash
from migrate import read,write,migrate


def marked_values(page):
    """Only a line through a matched chart numeral qualifies. Do not guess from proximity."""
    for item in page.get('unresolved',[]):
        if item.get('role')!='pdf_ink':continue
        for hit in item.get('hits',[]):
            x,y,r,b=hit['box_pt']
            cx,cy=(x+r)/2,(y+b)/2
            matches=[]
            for entry in page.get('object_checks',[]):
                if entry.get('role')!='value' or entry.get('found') is not True:continue
                pts=entry.get('actual_centers_pt',[])
                label=entry.get('text','')
                if len(pts)!=len(label)*2:continue
                # The trace box and the extracted font em-box use different vertical metrics.
                if any(ch==hit['text'] and abs(px-cx)<(r-x)/4 and abs(py-cy)<(b-y)/4
                       for ch,px,py in zip(label,pts[0::2],pts[1::2])):
                    matches.append(entry['id'])
            if len(matches)==1:yield matches[0]


def targets(version,trials,plan):
    pages=read(version/'pages.json')
    rendered=read(version/'audit.json')['preview']
    if rendered.get('state')!='exported':return
    for i,(pg,pdf) in enumerate(zip(pages,rendered['pages'])):
        ids=set(marked_values(pdf))
        if not ids:continue
        for j,b in enumerate(plan['pages'][i]['blocks']):
            ref=b.get('from')
            if ref not in trials or 'label_position' in b or 'equation_corner' in b:continue
            matches=[s for s in pg['shapes'] if s.get('idx')==b['slot'] and 'chart_content' in s]
            if len(matches)==1 and matches[0]['id'] in ids:
                yield i,j,matches[0]['id'],ref


def chart(slide,shape_id):
    shape,=[s for s in slide.shapes if s.shape_id==shape_id and s.has_chart]
    return shape.chart_part


def stable(a,b,prior,later,touched):
    """Undo only the selected label-position attributes and demand an identical chart graph."""
    from pptx.opc.oxml import serialize_part_xml
    base=Presentation(a/'talk.pptx')
    changed=Presentation(b/'talk.pptx')
    pages={i for i,_,_,_,_ in touched}
    for i,(old,new) in enumerate(zip(prior,later)):
        if old['layout']!=new['layout']:return False
        if i not in pages:
            if old['png_sha256']!=new['png_sha256'] or old['science_sha256']!=new['science_sha256']:return False
        elif new['rank'][0] or new['rank'][1]:return False
        if old['min_pt'] is not None and (new['min_pt'] is None or new['min_pt']<old['min_pt']):return False
    for i,_,shape_id,ref,choice in touched:
        old=chart(base.slides[i],shape_id)
        new=chart(changed.slides[i],shape_id)
        root=deepcopy(new._element)
        pos=position_node(root)
        if pos.get('val')!=POSITIONS[choice]:return False
        pos.set('val',position_node(old._element).get('val'))
        if graph_hash(old)!=graph_hash(new,serialize_part_xml(root)):return False
    return True


def retry(case,work,version,summaries,deadline,estimate,score):
    """Only accept an improvement with zero new warnings, using the same layout and original data."""
    history=[]
    plan=read(version/'migration.json')['original']
    trials=plan['label_trials']
    requests=list(targets(version,trials,plan))
    if not requests:return version,summaries,[{'status':'unchanged','reason':'no eligible printed label crossing'}]
    for k in range(max(len(trials[ref]) for _,_,_,ref in requests)):
        if deadline and time.monotonic()+max(35,estimate*1.6)>deadline:
            history.append({'status':'deferred','reason':'insufficient reserve'})
            break
        started=time.monotonic()
        candidate=deepcopy(plan)
        log=dict(path='label-%d'%(k+1),proposed={},status='rejected')
        history.append(log)
        try:
            touched=[]
            for i,j,shape_id,ref in requests:
                choice=trials[ref][k%len(trials[ref])]
                log['proposed'][ref]=choice
                b=candidate['pages'][i]['blocks'][j]
                b.update(allow_label_move=True,label_position=choice,
                         reason='Original order permits native label movement. A printed line crosses a matched value on '+ref)
                touched.append((i,j,shape_id,ref,choice))
            dest=work/log['path']
            dest.mkdir()
            write(dest/'request.json',candidate)
            migrate(dest/'request.json',dest/'version',case=case)
            options=[dict(layout=s['layout'],fit_cost=s['rank'][2]) for s in summaries]
            result=score(dest/'version',options)
            log['pages']=result
            if stable(version,dest/'version',summaries,result,touched):
                log['status']='accepted'
                log['elapsed_s']=round(time.monotonic()-started,3)
                return dest/'version',result,history
            log['reason']='the print, slide, original graph or layout check did not pass'
        except (ValueError,KeyError,IndexError,TypeError,OSError,RuntimeError) as error:
            log['reason']=str(error)
        estimate=max(estimate,time.monotonic()-started)
        log['elapsed_s']=round(time.monotonic()-started,3)
    return version,summaries,history
