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
    anchor(case,plan,'start','sha256')
    need(n==len(Presentation(plan['start']).slides),'one page per original slide required')
    for row in pages:
        need(isinstance(row.get('ops'),list) and not set(row).intersection(('old_pages','blocks','title_from','captions')),
             'supply an explicit list of edits per page, empty for unchanged pages')
    return plan
