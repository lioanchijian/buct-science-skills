"""One local command, with recoverable versions. No uploads or network clients."""
import subprocess,runtime_budget as budget
import argparse,sys,os,time,shutil,json,tempfile,hashlib
from pathlib import Path
from stage import stage,load,save,sha
from deliver import collect,pattern,required_fields
from completion import certify,select,operation
from scope_review import reference_session

S=Path(__file__).resolve().parent


def state(path,record):
    part=path.with_suffix('.tmp')
    save(part,record)
    os.replace(part,path)


def identity(case,request,auto):
    doc=load(case)
    plan=load(request)
    if doc.get('case_id')!=plan.get('case_id') or 'output_contract' not in doc:
        raise ValueError('case, contract or request identity missing')
    files=[case,request]
    for key in ['start','template']:
        if plan.get(key):files.append(Path(plan[key]))
    for pg in plan['pages']:
        files.extend(Path(r['file']) for r in pg.get('sources',[]))
        files.extend(Path(b['image']) for b in pg.get('blocks',[]) if b.get('image'))
        files.extend(Path(op['after']) for op in pg.get('ops',[]) if op.get('op')=='picture')
    from order_check import sheet_hashes
    return dict(inputs={str(p.resolve()):sha(p) for p in set(files) if p.is_file()},orders=sheet_hashes(case),
                environment=budget.environment(),scripts={p.name:sha(p) for p in sorted(S.glob('*.py'))},choose=auto)


def generate(case,request,folder,auto,deadline):
    mode=operation(load(case),load(request))
    if auto:
        if mode!='migrate' or not (S/'migrate.py').is_file():raise ValueError('--choose requires the migration skill')
        from choose import choose
        return choose(case,request,folder/'layout',deadline)
    version=folder/'version'
    if mode=='revise':
        from edit import revise
        revise(request,version)
    elif mode=='migrate':
        from migrate import migrate
        migrate(request,version,case=case)
    else:
        from deck import build
        build(request,version)
    return version


def inventory(contract,stage_dir,requested):
    if requested:return requested
    available=sorted(p.name for p in stage_dir.iterdir() if p.is_file() and p.name!='result.json')
    if isinstance(contract,dict) and 'allowed_files' in contract:
        return [f for f in available if any(pattern(f,p) for p in contract['allowed_files'])]
    required=contract.get('required_files',[]) if isinstance(contract,dict) else []
    keys=set(required_fields(contract))
    include_audit=bool(keys & {'plan','mapping','audit'})
    return [f for f in available if f in ('presentation.pptx','presentation.pdf') or
            include_audit or any(pattern(f,p) for p in required)]


@reference_session()
def run_stages(case,request,work,output,choose=False,resume=False,files=None,budget_s=720):
    start=time.monotonic()
    deadline=start+budget_s
    case,request,work,output=[Path(k).resolve() for k in (case,request,work,output)]
    if work==output or work in output.parents or output in work.parents:raise ValueError('use distinct work and output locations')
    if output.exists() and (not output.is_dir() or any(output.iterdir())):raise ValueError('use an empty output location')
    work.mkdir(parents=True,exist_ok=True)
    ledger=work/'state.json'
    inputs=identity(case,request,choose)
    if ledger.exists():
        previous=load(ledger)
        if not resume or previous['identity']!=inputs:raise ValueError('changed inputs or code. Use fresh work, or --resume for identical inputs.')
        prior=previous.get('version')
    else:
        if any(work.iterdir()):raise ValueError('choose empty work')
        prior=None
    rundir=work/('run-%03d'%(1+len(list(work.glob('run-*')))))
    rundir.mkdir()
    budget.configure(deadline,rundir/'events.jsonl')
    log=dict(identity=inputs,run=rundir.name,phase='preflight',version=prior,limits_s=budget_s,agent_request_target=48,agent_requests=None,stages=[])
    if prior:log['audit_sha256']=previous['audit_sha256']
    def checkpoint(name,**more):
        elapsed=time.monotonic()-start
        left=max(0,budget_s-elapsed)
        log['stages'].append(dict(name=name,elapsed_s=round(elapsed,3),remaining_s=round(left,3)))
        budget.record(name,elapsed_s=round(elapsed,3))
        log.update(phase=name,elapsed_s=round(elapsed,3),remaining_s=round(left,3),**more)
        state(ledger,log);state(rundir/'run.json',log)
    checkpoint('preflight')
    try:
        budget.remaining(reserve=3)
        from order_check import check
        raw=load(request)
        chosen_request=request
        if 'bind_original' in raw:
            from brief import prepare
            raw=prepare(case,raw,choose)
            chosen_request=rundir/'resolved.json'
            save(chosen_request,raw)
            log['resolved_sha256']=sha(chosen_request)
        log['order']=check(case,raw)
        checkpoint('generate')
        if prior:
            version=work/prior
            if sha(version/'audit.json')!=previous['audit_sha256']:raise ValueError('prior audit changed')
            if load(version/'audit.json')['preview'].get('state')!='exported':
                from deck import render,Presentation
                updated=rundir/'rendered'
                shutil.copytree(version,updated,ignore=shutil.ignore_patterns('talk.pdf','page-*.png'))
                a=load(updated/'audit.json')
                src=updated/'talk.pptx'
                if sha(src)!=a['sha256']:raise ValueError('stale presentation')
                a['preview']=render(src,updated,Presentation(src))
                save(updated/'audit.json',a)
                version=updated
        else:
            version=generate(case,chosen_request,rundir,choose,deadline-min(150,budget_s*.2))
        checkpoint('native',version=version.relative_to(work).as_posix(),audit_sha256=sha(version/'audit.json'),
                   reused=bool(prior))
        budget.remaining(reserve=2)
        checkpoint('staging')
        default=rundir/'handoff'
        doc=stage(case,version,default)
        contract=load(case)['output_contract']
        chosen=inventory(contract,default,files)
        source=default
        checkpoint('staged',files=chosen)
        note=None
        try:
            budget.remaining(reserve=min(20,budget_s*.1))
            checkpoint('certifying')
            proofdir=rundir/'verification'
            proofdir.mkdir()
            checked,verified,ev=certify(case,version,proofdir)
            save(rundir/'verification.json',ev)
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,RuntimeError,OSError,AssertionError) as exc:
            note=type(exc).__name__+': '+str(exc)
            if isinstance(doc.get('exceptions'),list):doc['exceptions'].append({'requires_review':note})
        else:
            if deadline-time.monotonic()<=min(20,budget_s*.1):
                note='verification took remaining handoff margin; inspect native draft'
                if isinstance(doc.get('exceptions'),list):doc['exceptions'].append({'requires_review':note})
            else:doc,source=checked,verified
        doc=select(doc,contract,chosen)
        draft=rundir/'draft.json'
        save(draft,doc)
        if load(version/'audit.json').get('start_sha256'):
            from revision_review import report as revision_report
            try:
                review=revision_report(version,rundir,deadline-time.monotonic())
            except Exception as err:
                # No positive decision can be derived from the optional comparison.
                review=dict(reference_status='unavailable',reason=str(err)[:180])
            save(rundir/'revision-review.json',review)
        checkpoint('verified' if note is None else 'review',review=note)
        if identity(case,request,choose)!=inputs:raise ValueError('input changed during processing')
        budget.remaining(reserve=1)
        checkpoint('collecting')
        output.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent) as staging:
            folder=Path(staging)/'validated'
            collect(case,draft,folder,chosen,source,version if note is None else None)
            budget.remaining()
            if identity(case,request,choose)!=inputs:raise ValueError('input changed before handoff')
            budget.remaining()
            if output.exists():
                if any(output.iterdir()):raise ValueError('output changed')
                output.rmdir()
            folder.rename(output)
        checkpoint('delivered',result=doc.get('status','contract_without_status'),
                   output_sha256={f:sha(output/f) for f in [*chosen,'result.json']})
        print('Delivered',log['result'],'in',log['elapsed_s'],'seconds.',note or '')
        return log
    except Exception as err:
        checkpoint('stopped',result='partial',stopped_at=log['phase'],reason=type(err).__name__+': '+str(err))
        raise


def execute(case,request,work,output,choose=False,resume=False,files=None,budget_s=720):
    if not 0<budget_s<=720:raise ValueError('Choose a positive budget up to 720 seconds')
    command=[sys.executable,'-B','-X','utf8',str(S/'workflow.py'),*map(str,(case,request,work,output)),
             '--budget-s',str(budget_s),'--worker']
    if choose:command.append('--choose')
    if resume:command.append('--resume')
    if files:command+=['--files',*files]
    statefile=Path(work)/'state.json'
    prev=statefile.read_bytes() if statefile.exists() else None
    try:subprocess.run(command,timeout=budget_s,check=True)
    except subprocess.TimeoutExpired:
        reason='deadline exceeded; no new completion claim. Recheck the last saved version before resuming.'
        if statefile.is_file() and statefile.read_bytes()!=prev:
            item=load(statefile)
            if item.get('phase')!='delivered':
                item.update(stopped_at=item['phase'],phase='stopped',result='partial',reason=reason,remaining_s=0)
                state(statefile,item)
                state(Path(work)/item['run']/'run.json',item)
        else:
            # No checkpoint yet. Preserve even an existing resume directory unchanged.
            print('partial: preflight incomplete',file=sys.stderr)
        raise TimeoutError(reason)
    return load(statefile)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('case','request','work','output'):parser.add_argument(name,type=Path)
    parser.add_argument('--files',nargs='+',help='Exact subset of generated attachments required by the case')
    parser.add_argument('--resume',action='store_true',help='Verify the recorded version and retry delivery to an empty destination')
    if (S/'migrate.py').is_file():parser.add_argument('--choose',action='store_true',help='Try feasible whole-slot layout assignments')
    parser.add_argument('--budget-s',type=float,default=720,help='Wall-time cap, at most 720 s')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=vars(parser.parse_args())
    if not 0<args['budget_s']<=720:parser.error('positive budget up to 720 seconds required')
    worker=args.pop('worker')
    (run_stages if worker else execute)(**args)
