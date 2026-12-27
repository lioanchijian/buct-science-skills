"""Check explicit talk constraints against the user order, again at certification.
Natural-language instructions still require a human/agent reading the original brief.
"""
import json,math,hashlib,unicodedata
from pathlib import Path

def need(ok,what):
    if not ok:raise ValueError('Presentation order: '+what)


def sha(p):
    with Path(p).open('rb') as f:
        h=hashlib.sha256()
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def local(parent,name):
    need(isinstance(name,str) and name.strip() and '://' not in name and
         not name.startswith(('//','\\\\')),'supply local file paths')
    file=Path(name)
    return file if file.is_absolute() else parent/file


def orders(casefile):
    path=Path(casefile).resolve()
    case=json.loads(path.read_text('utf-8-sig'))
    result=[(path,case)]
    for alias in ('slide_workorder','slide_workorder_file'):
        if alias not in case:continue
        value=case[alias]
        if isinstance(value,dict):
            result.append((path,value))
        else:
            other=local(path.parent,value)
            need(other.suffix.lower()=='.json' and other.is_file(),'linked slide work order missing')
            data=json.loads(other.read_text('utf-8-sig'))
            need(isinstance(data,dict),'linked slide work order must be a JSON object')
            result.append((other,data))
    # The public interface also places the order next to case.json without a link.
    standard=path.parent/'artifacts'/'slide-workorder.json'
    if standard.is_file() and all(p.resolve()!=standard.resolve() for p,_ in result):
        data=json.loads(standard.read_text('utf-8-sig'))
        need(isinstance(data,dict),'standard slide work order must be an object')
        result.append((standard,data))
    for origin,item in result:
        need(item.get('case_id',case['case_id'])==case['case_id'],'linked case ID differs')
        yield origin,item
        for k in ('requirements','constraints','presentation_constraints'):
            if isinstance(item.get(k),dict):yield origin,item[k]


def facts(casefile):
    """Resolve explicit, auditable constraints only. A missing link may not become a free choice."""
    result=[]
    for origin,row in orders(casefile):
        for key in ('slide_count','required_slide_count','num_slides','audience','target_audience',
                    'duration_seconds','duration_minutes','time_limit_seconds','max_duration_s',
                    'time_budget_s','exact_duration_seconds','template_sha256','target_sha256',
                    'start_sha256','starting_deck_sha256','protected_pages','editable_pages','allowed_edits','required_edits'):
            if key in row:result.append((origin,key,row[key]))
        for key,target in [('template','template'),('template_file','template'),('starting_deck','start'),
                           ('start','start'),('source_pptx','start')]:
            if key not in row:continue
            obj=row[key]
            if isinstance(obj,dict):
                if 'sha256' in obj:result.append((origin,target+'_sha256',obj['sha256']))
                obj=obj.get('path',obj.get('file'))
                if obj is None:continue
            if obj is None:continue
            if isinstance(obj,str) and not obj.lower().endswith(('.pptx','.potx')):
                # A named theme by itself is not a concrete file.
                continue
            files={p.resolve() for p in (local(origin.parent,obj),local(Path(casefile).resolve().parent,obj))
                   if p.is_file()}
            need(files,'missing required '+key+' '+str(obj))
            hashes={sha(p) for p in files}
            need(len(hashes)==1,'ambiguous required '+key+' '+str(obj))
            result.append((origin,target+'_sha256',hashes.pop()))
    return result


def sheet_hashes(casefile):
    hashes={str(p.resolve()):sha(p) for p in dict.fromkeys(f for f,_ in orders(casefile))}
    for i,(_,key,v) in enumerate(facts(casefile)):
        if key.endswith('_sha256'):hashes[str(i)+'-'+key]=v
    return hashes


def same(a,b):
    if type(a) in (int,float) and type(b) in (int,float):return a==b
    if type(a)!=type(b):return False
    if isinstance(a,list):return len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
    if isinstance(a,dict):return a.keys()==b.keys() and all(same(a[k],b[k]) for k in a)
    return a==b


def scope(plan,key,rules):
    need(plan.get('start') and any('ops' in r for r in plan['pages']),'edit restrictions require an edit plan')
    pages={p['page']:p for p in plan['pages']}
    edits=[(i,op) for i,p in pages.items() for op in p.get('ops',[])]
    edits.extend((i,{'op':'notes','before':p.get('notes_before'),'after':p['notes']}) for i,p in pages.items() if p.get('notes'))
    need(isinstance(rules,list),key+' must be a list')
    if key in ('protected_pages','editable_pages'):
        need(all(type(n)==int and n in pages for n in rules) and len(set(rules))==len(rules),
             'invalid original page in '+key)
        allowed=set(rules) if key=='editable_pages' else set(pages)-set(rules)
        for i,op in edits:need(i in allowed,'change not permitted on original page '+str(i))
        for dst,src in enumerate(plan.get('page_order',[]),1):
            if src!=dst:need(src in allowed and dst in allowed,'protected page moved')
        return
    for rule in rules:
        need(isinstance(rule,dict) and type(rule.get('page'))==int and rule['page'] in pages and
             rule.get('op') in ('text','cell','cell_fill','picture','chart','point','notes') and
             (rule['op']=='notes' or type(rule.get('id'))==int) and
             not set(rule)-{'page','op','id','cell','before','after','series','category'},
             'provide explicit page, op and object id for each allowed edit')
    if key=='required_edits':
        pool=[dict(op,page=i) for i,op in edits]
        choices=[[j for j,e in enumerate(pool) if all(k in e and same(v,e[k]) for k,v in r.items())] for r in rules]
        owners={}
        def cover(i,seen):
            for j in choices[i]:
                if j in seen:continue
                seen.add(j)
                if j not in owners or cover(owners[j],seen):
                    owners[j]=i
                    return True
            return False
        for i,r in enumerate(rules):
            need(cover(i,set()),'missing required edit on original page '+str(r['page']))
        return
    for i,op in edits:
        actual=dict(op,page=i)
        need(any(all(k in actual and same(v,actual[k]) for k,v in r.items()) for r in rules),
             'unauthorized '+str(op.get('op'))+' on original page '+str(i))
    need(not plan.get('page_order') or plan['page_order']==list(range(1,len(pages)+1)),
         'page reordering is outside the allowed edits')


def check(casefile,plan,slide_count=None):
    constraints=facts(casefile)
    # Cell styling requires a matching original order, even for an otherwise open edit.
    approved=[dict(rule) for _,key,rows in constraints if key in ('allowed_edits','required_edits') and isinstance(rows,list)
              for rule in rows if isinstance(rule,dict) and rule.get('op')=='cell_fill']
    for page in plan['pages']:
        for op in page.get('ops',[]):
            if op.get('op')!='cell_fill':continue
            actual=dict(op,page=page['page'])
            need(any(set(('page','id','cell','before','after'))<=set(rule) and
                     all(k in actual and same(v,actual[k]) for k,v in rule.items()) for rule in approved),
                 'cell_fill needs permission for this original cell, text and color')
    if not constraints:return {}
    count=slide_count if slide_count is not None else len(plan['pages'])
    times=[p.get('seconds') for p in plan['pages']]
    need(all(type(t) in (float,int) and math.isfinite(t) and t>=0 for t in times),'invalid speaking times')
    duration=sum(times)
    records=[]
    for origin,key,val in constraints:
        if key in ('slide_count','required_slide_count','num_slides'):
            if not plan.get('sparse') or slide_count is not None:
                need(type(val)==int and val>0 and val==count,key+' requires '+str(val)+' slides, got '+str(count))
        elif key in ('audience','target_audience'):
            norm=lambda x:' '.join(unicodedata.normalize('NFC',x).split())
            actual=plan.get('audience')
            need(isinstance(actual,str) and isinstance(val,str) and norm(val) and norm(actual)==norm(val),
                 key+' differs from requested audience')
        elif key.endswith('_sha256'):
            target='template' if key in ('target_sha256','template_sha256') else 'start'
            path=plan.get(target)
            need(isinstance(val,str) and isinstance(path,str) and Path(path).is_file() and sha(path)==val.lower(),
                 'wrong or missing '+target+' for '+key)
        elif key in ('allowed_edits','required_edits','protected_pages','editable_pages'):
            # Sparse original pages are expanded by revise before the independent check.
            if not plan.get('sparse') or slide_count is not None:scope(plan,key,val)
        else:
            need(type(val) in (int,float) and math.isfinite(val) and val>0,'invalid '+key)
            limit=val*60 if key=='duration_minutes' else val
            ok=duration==limit if key=='exact_duration_seconds' else duration<=limit
            need(ok,'speaking time '+str(duration)+' s conflicts with '+key+' '+str(val))
        records.append(dict(source=origin.name,field=key))
    return dict(sources=[dict(file=p.name,sha256=sha(p)) for p in dict.fromkeys(f for f,_ in orders(casefile))],
                slides=count,seconds=duration,audience=plan.get('audience'),checked=records)
