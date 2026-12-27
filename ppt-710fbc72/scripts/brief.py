"""Resolve an explicit short request into an ordinary, inspectable, hash-bound plan."""
from copy import deepcopy
from pathlib import Path
from pptx import Presentation
from order_check import facts,sha,need


def anchor(case,plan,name,field):
    file=plan.get(name)
    need(isinstance(file,str) and Path(file).is_file(),'missing '+name+' file')
    original=sha(file)
    keys=('template_sha256','target_sha256') if name=='template' else ('start_sha256','starting_deck_sha256')
    locked=[v for _,k,v in facts(case) if k in keys]
    if field in plan:locked.append(plan[field])
    need(locked,'bind_original needs an order file reference or a reviewed '+field)
    need(all(isinstance(v,str) and v.lower()==original for v in locked),name+' revision differs')
    plan[field]=original


def prepare(case,raw,choose):
    plan=deepcopy(raw)
    need(plan.pop('bind_original') is True,'bind_original must be true or omitted')
    need(not plan.get('sparse') and not plan.get('omit'),'use the full request for sparse plans or omissions')
    pages=plan['pages']
    need(pages and [r['page'] for r in pages]==list(range(1,len(pages)+1)) and
         all(type(r['page'])==int for r in pages),'supply each original page in order')
    n=len(pages)
    need(type(plan.setdefault('count',n))==int and plan['count']==n,'inconsistent brief count')
    need(choose,'add --choose for the short migration path')
    anchor(case,plan,'start','start_sha256')
    anchor(case,plan,'template','target_sha256')
    from migrate import key,label,lookup
    src=Presentation(plan['start'])
    need(n==len(src.slides),'one page per original slide required')
    lookup(src)
    for i,(pg,slide) in enumerate(zip(pages,src.slides),1):
        need(not set(pg).intersection(('blocks','old_pages','title_from','title','ops','notes','notes_before')),
             'for manual mapping, rewriting or note edits use the full plan on page '+str(i))
        title=slide.shapes.title
        need(title is not None and title.has_text_frame and title.text.strip(),'verify title manually on page '+str(i))
        pg.update(old_pages=[i],title_from=key(i,title),title=title.text,blocks=[])
        captions=pg.pop('captions',{})
        need(isinstance(captions,dict),'use an object path to caption map')
        for obj in slide.shapes:
            if obj.shape_id==title.shape_id:continue
            ref=key(i,obj)
            kind=label(obj)
            block={'from':ref}
            if kind=='chart':block['retain_native']=True
            elif kind=='image':
                cap=captions.pop(ref,None)
                need(isinstance(cap,str) and cap.strip(),'supply a verified caption for '+ref)
                block['caption']=cap
            elif kind=='table':block['pt']=17
            elif kind=='text':block['pt']=18
            else:raise ValueError('Use full object mapping for '+kind+' '+ref)
            pg['blocks'].append(block)
        # A real title is already bound above. An empty body is legal only
        # when the original contains that title and no other shapes.
        need(not captions,'unmatched caption on page '+str(i))
        if not pg['blocks']:
            need(len(slide.shapes)==1 and pg['title'].strip(),'verify title-only source on page '+str(i))
    return plan
