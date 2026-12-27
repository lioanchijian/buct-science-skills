"""Try bounded native migrations, re-open saved slides and compare actual rendered candidates."""
from copy import deepcopy
import time,json,hashlib
from pathlib import Path
from migrate import suggest,migrate,read,write,layouts
from pptx import Presentation


def bind_page(page,result,option):
    if option['unassigned'] or option.get('native_review'):
        raise ValueError('unresolved objects in layout '+str(option['layout']))
    slots={r['ref']:r for r in option['assignment']}
    pg=deepcopy(page)
    if pg.get('title_from')!=result['title_from']:
        raise ValueError('confirm each title source before automatic selection')
    if set(slots)!={b['from'] for b in pg['blocks']}:
        raise ValueError('automatic mapping requires all source leaves exactly once')
    pg['layout']=option['layout']
    for b in pg['blocks']:
        chosen=slots[b['from']]
        if b.get('slot',chosen['slot'])!=chosen['slot']:raise ValueError('requested slot changed')
        b['slot']=chosen['slot']
        if 'chart_box' in chosen:
            if (chosen['role']!='chart' or b.get('retain_native') is not True or
                    'box' in b or 'abs_pt' in b):
                raise ValueError('Only automatic native chart placement may use the title inset')
            b['box']=chosen['chart_box']
        if chosen['role'] in ('table','text') and 'pt' not in b:
            ceiling=chosen['max_estimated_pt']
            b['pt']=min(ceiling,18 if chosen['role']=='table' else 21)
    return pg


def content_key(page,source,index):
    """Native text, values, source objects, grid structure, chart metadata and pictures."""
    keys=('text','table_cells','table_grid','chart_content','image_sha256','alt','idx')
    fields={k:page.get(k) for k in ('notes','claim','sources','seconds','notation_verified')}
    fields['shapes']=[{k:s.get(k) for k in keys} for s in page['shapes']]
    fields['map']={k:[m for m in v if m['page']==index] for k,v in source['used'].items()
                   if any(m['page']==index for m in v)}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def regressions(reference,current):
    if len(reference)!=len(current):return ['page count']
    warnings=[]
    for old,new in zip(reference,current):
        for k in ('page','layout','science_sha256'):
            if old[k]!=new[k]:warnings.append([old['page'],k])
        for k,n in old['checks'].items():
            if new['checks'][k]>n:warnings.append([old['page'],k])
        if old['min_pt'] is not None and (new['min_pt'] is None or new['min_pt']<old['min_pt']):
            warnings.append([old['page'],'smaller type'])
        if old['png_sha256'] and old['png_sha256']!=new['png_sha256']:
            warnings.append([old['page'],'render changed; no automatic acceptance'])
    return warnings


def whole_rank(trial):
    pages=trial[0]['pages']
    return (max(r['rank'][0] for r in pages),sum(r['rank'][0] for r in pages),
            sum(r['rank'][1] for r in pages),sum(r['rank'][2] for r in pages))


def score(folder,proposals):
    """Hard failures first, then real per-page warnings and the geometric tie break."""
    audit=read(folder/'audit.json')
    pages=read(folder/'pages.json')
    styles=read(folder/'styles.json')
    source=read(folder/'migration.json')
    actual=Presentation(folder/'talk.pptx')
    rendered=audit['preview']
    ok=rendered.get('state')=='exported' and len(rendered.get('pages',[]))==len(pages)
    if len(actual.slides)!=len(proposals) or len(pages)!=len(proposals):raise ValueError('incomplete result')
    if source['unmapped_objects'] or source['unassigned_pages'] or styles['changed_parts']:
        raise ValueError('source or style fidelity failure')
    from reading_direction import printed
    observed=printed(folder/'talk.pdf',actual,rendered,read(folder/'plan.json')) if ok else None
    summaries=[]
    for i,opt in enumerate(proposals):
        style=styles['pages'][i]
        p=pages[i]
        proof=rendered['pages'][i] if ok else {}
        unread=proof.get('legibility',{})
        if not style['layout_matches'] or str(layouts(actual)[opt['layout']].part.partname)!=style['layout']:
            raise ValueError('candidate did not preserve assigned layout')
        counts=dict(direction=observed[i]['issues'] if observed else 1,unmeasured=unread.get('unmeasured',0),
            scientific_review=sum(1 for n in p.get('number_review',[]) if n.get('state')!='quote_token'),
            missing_objects=sum(1 for c in proof.get('object_checks',[]) if c.get('found') is not True),

            render_missing=int(not ok),lost=len(proof.get('missing_text_candidates',[])),
            unresolved=len(proof.get('unresolved',[])),outside=len(unread.get('outside',[])),
            layout_wrong=int(not style['layout_matches']),collisions=len(style['collisions']),
            alerts=sum(len(row['alerts']) for row in style['shapes']),
            geometry=len(p['geometry']),low_contrast=len(unread.get('low_contrast',[])),
            mixed=len(unread.get('mixed_background',[])),issues=len(p['issues']))
        hard=sum(counts[k] for k in ('direction','render_missing','lost','unresolved','outside','layout_wrong','collisions','unmeasured','scientific_review','missing_objects','low_contrast','mixed'))
        rank=[hard,sum(counts.values()),opt['fit_cost'],opt['layout']]
        summaries.append(dict(page=i+1,layout=opt['layout'],rank=rank,checks=counts,
                              science_sha256=content_key(p,source,i+1),min_pt=proof.get('min_pt'),png_sha256=proof.get('sha256')))
    return summaries


def choose(case,request,work,deadline=None):
    """Automatic choice is limited to one-to-one pages with identified, whole-slot content."""
    work=Path(work)
    work.mkdir(exist_ok=False,parents=True)
    plan=read(request)
    if plan.get('label_trials'):
        from order_check import check
        check(case,plan)
    scan=work/'scan.json'
    suggest(plan['start'],plan['template'],scan,case,request=plan)
    rows=read(scan)['source']
    candidates=[]
    manual=[]
    reusable=[]
    for pg,row in zip(plan['pages'],rows):
        choices=[o for o in row['candidates'] if not o['unassigned'] and not o.get('native_review')]
        if not choices:
            manual.append(dict(page=row['old_page'],options=[dict(layout=o['layout'],
                unassigned=o['unassigned'],objects=o.get('native_review',[])) for o in row['candidates']]))
        else:
            reusable.append(dict(page=row['old_page'],proposed=bind_page(pg,row,choices[0])))
        candidates.append(choices)
    if manual:
        write(work/'manual-mapping.json',dict(start_sha256=read(scan)['start_sha256'],
              target_sha256=read(scan)['target_sha256'],needs_mapping=manual,
              provisional_only=reusable,rendered=False))
        raise ValueError('No feasible automatic layout on page '+', '.join(str(v['page']) for v in manual)+
                         '. Keep scan.json and manual-mapping.json. Check every provisional slot before rendering.')
    history=[]
    trials=[]
    for k in range(max(len(a) for a in candidates)):
        if k and deadline and time.monotonic()+max(35,history[-1]['elapsed_s']*1.5)>deadline:break
        started=time.monotonic()
        opts=[options[k] if k<len(options) else options[0] for options in candidates]
        test=work/('trial-%d'%(k+1))
        test.mkdir()
        run=dict(path=test.name,layouts=[o['layout'] for o in opts])
        try:
            trial=deepcopy(plan)
            trial['pages']=[bind_page(p,row,opt) for p,row,opt in zip(plan['pages'],rows,opts)]
            write(test/'request.json',trial)
            migrate(test/'request.json',test/'version',case=case)
            run['pages']=score(test/'version',opts)
            trials.append((run,trial,opts))
        except (ValueError,KeyError,IndexError,TypeError,OSError,RuntimeError) as error:
            run['failure']=str(error)
        run['elapsed_s']=round(time.monotonic()-started,3)
        history.append(run)
        write(work/'selection.json',dict(phase='trial',trials=history))
    if not trials:raise ValueError('no valid native draft. Inspect selection.json')
    best=[min(range(len(trials)),key=lambda k:trials[k][0]['pages'][i]['rank']) for i in range(len(rows))]
    selected=[trials[k][0]['pages'][i] for i,k in enumerate(best)]
    fallback=min(trials,key=whole_rank)
    version=work/fallback[0]['path']/'version'
    delivered=fallback[0]['pages']
    check=dict(status='single-trial',issues=[])
    if len(set(best))>1:
        check=dict(status='fallback',issues=['insufficient time to render combined draft'])
        if not deadline or time.monotonic()+max(35,max(x[0]['elapsed_s'] for x in trials)*1.5)<deadline:
            chosen=deepcopy(plan)
            chosen['pages']=[trials[k][1]['pages'][i] for i,k in enumerate(best)]
            write(work/'combined.json',chosen)
            try:
                migrate(work/'combined.json',work/'combined',case=case)
                options=[trials[k][2][i] for i,k in enumerate(best)]
                merged=score(work/'combined',options)
                issues=regressions(selected,merged)
                check=dict(status='fallback' if issues else 'accepted',issues=issues,pages=merged)
                if not issues:version,delivered=work/'combined',merged
            except (ValueError,KeyError,TypeError,IndexError,OSError,RuntimeError) as error:
                check['issues']=[type(error).__name__+': '+str(error)]
    else:
        version=work/trials[best[0]][0]['path']/'version'
        delivered=selected
    if plan.get('label_trials'):
        from label_trials import retry
        version,delivered,steps=retry(case,work,version,delivered,deadline,max(row['elapsed_s'] for row in history),score)
        write(work/'label-trials.json',steps)
    write(work/'selection.json',dict(phase='selected',trials=history,preferred=selected,combination=check,
          version=version.relative_to(work).as_posix(),chosen=delivered))
    return version
