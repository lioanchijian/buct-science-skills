"""Dictionary-driven CSV/SQLite analysis. Paths in a plan are relative to the plan."""
import csv, json, sys, platform, datetime, warnings, shutil, sqlite3, traceback
from decimal import Decimal, InvalidOperation, Inexact, localcontext
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
import numpy as np
import scipy
from inference import need,describe,groups,paired,association,holm
from inspect_case import sha,db,quote,tables
from interpretation import write_report
from proportions import binary_job

def safe(v):
    if isinstance(v,dict):return {str(k):safe(t) for k,t in v.items()}
    if isinstance(v,(list,tuple,np.ndarray)):return [safe(t) for t in v]
    if isinstance(v,np.generic):return safe(v.item())
    if isinstance(v,float) and not np.isfinite(v):return None
    return v

def save(path,x):
    path.write_text(json.dumps(safe(x),indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')

def write(path,rows,fields):
    with path.open("w",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

def snapshot(src, target, item):
    """Freeze committed data, including WAL frames that are absent from the main file."""
    if target.exists():
        raise FileExistsError(target)
    if not item.get("table"):
        before = sha(src)
        shutil.copyfile(src, target)
        need(before == sha(target) == sha(src), "source changed while copying")
        return "byte-preserving copy"
    with closing(db(src)) as origin, closing(sqlite3.connect(target)) as dest:
        origin.execute("BEGIN")
        need(item["table"] in tables(origin), "SQLite table not found: " + str(item["table"]))
        origin.backup(dest)
        dest.execute("PRAGMA journal_mode=DELETE").fetchone()
        need(dest.execute("PRAGMA quick_check").fetchall() == [("ok",)], "SQLite snapshot check")
    return "SQLite online backup of committed data; hash refers to the standalone snapshot"

def read(p,t,cfg):
    need(p.is_file(),"missing input "+p.name)
    if t:
        with closing(db(p)) as con:
            need(t in tables(con),"SQLite table not found: "+str(t))
            q='SELECT * FROM '+quote(t)
            cur=con.execute(q)
            fields=[r[0] for r in cur.description]
            rows=cur.fetchall()
            schema=con.execute("PRAGMA table_info("+quote(t)+")").fetchall()
            info=dict(sql=q,pragma=schema,sqlite_types={k:dict(Counter(type(r[i]).__name__ for r in rows)) for i,k in enumerate(fields)})
    else:
        with p.open(encoding=cfg.get('encoding','utf-8-sig'),newline='') as f:
            it=csv.reader(f,delimiter=cfg.get('delimiter','\t' if p.suffix=='.tsv' else ','),strict=True)
            fields=next(it)
            rows=list(it)
            info=dict(logical_records="header excluded, 1-based")
    need(fields and len(set(fields))==len(fields) and '' not in fields,"duplicate or missing header")
    need(rows and all(len(r)==len(fields) for r in rows),"empty source or ragged rows")
    return [dict(zip(fields,r)) for r in rows],dict(fields=fields,n=len(rows),sha256=sha(p),**info)

def reconcile(rows,other,mapping,cfg):
    need(mapping,"declare mirror map")
    need(len(set(mapping.values()))==len(mapping),"mirror columns must be one-to-one")
    need(set(mapping)<=set(rows[0]) and set(mapping.values())<=set(other[0]),"mirror fields missing")
    def canon(row,second):
        vals=[]
        for k,v in mapping.items():
            z=row[v if second else k]
            f=cfg["fields"].get(k,{})
            st=str(z).strip()
            if z is None or st in f.get("missing",cfg.get("missing",[""])): vals.append(None)
            elif f.get("type","text")=="number":
                try:
                    val=Decimal(st.replace("−", "-"))
                    vals.append(val if val.is_finite() else st)
                except InvalidOperation:vals.append(st)
            else:vals.append(st)
        return tuple(vals)
    x=Counter(canon(r,False) for r in rows)
    y=Counter(canon(r,True) for r in other)
    def diff(a,b):
        d=a-b
        return dict(n=sum(d.values()),examples=[dict(values=list(map(str,k)),count=v) for k,v in list(d.items())[:5]])
    return dict(match=x==y,fields=mapping,only_source=diff(x,y),only_mirror=diff(y,x),
                unmapped_source=sorted(set(rows[0])-set(mapping)),
                unmapped_mirror=sorted(set(other[0])-set(mapping.values())))

def decimal(x):
    value = Decimal(str(x).strip().replace("−", "-"))
    if not value.is_finite() or abs(value.adjusted()) > 500:
        raise ValueError("not a finite measurement in the supported range")
    return value

def numeric_rule(field, spec):
    scale, offset = decimal(spec.get("scale", 1)), decimal(spec.get("offset", 0))
    lo = decimal(spec["min"]) if spec.get("min") is not None else None
    hi = decimal(spec["max"]) if spec.get("max") is not None else None
    need(scale != 0 and (lo is None or hi is None or lo <= hi),
         "invalid scale or reversed limits for " + field)
    return scale, offset, lo, hi

def signature(row):
    return tuple((type(x).__name__, x) for x in row.values())


def raw_audit(rows,cfg,out):
    """Inspect original rows before conversion, deduplication and complete-case selection."""
    logs={k:[] for k in ('missing','duplicate','outlier','mismatch')}
    seen={}
    def record(k,i,col,value,why):
        logs[k].append(dict(record=i,field=col,raw=value,reason=why))
    for i,r in enumerate(rows,1):
        sig=signature(r)
        if sig in seen:record('duplicate',i,'*','','exact copy of '+str(seen[sig]))
        else:seen[sig]=i
    for k in rows[0]:
        spec=cfg['fields'].get(k,{})
        missing=spec.get('missing',cfg.get('missing',['']))
        numeric=[]
        for i,r in enumerate(rows,1):
            val=r[k]
            s=str(val).strip()
            if val is None or s in missing:
                record('missing',i,k,val,'SQL NULL' if val is None else 'blank or declared code')
            elif spec.get('type')=='number':
                try:
                    v=float(decimal(s))
                    if not np.isfinite(v):raise ValueError
                    numeric.append((i,v))
                except (ValueError,InvalidOperation,OverflowError):
                    record('mismatch',i,k,val,'invalid numeric input')
            elif spec.get('type')=='category' and 'levels' in spec and spec.get('map',{}).get(s,s) not in spec['levels']:
                record('mismatch',i,k,val,'undeclared category')
            elif spec.get('type')=='date':
                try:datetime.datetime.strptime(s,spec['format'])
                except ValueError:record('mismatch',i,k,val,'invalid date')
        if len(numeric)>=4:
            q1,q3=np.percentile([v for _,v in numeric],[25,75])
            delta=(q3-q1)*1.5
            for i,v in numeric:
                if v<q1-delta or v>q3+delta:
                    record('outlier',i,k,rows[i-1][k],'raw pooled IQR screen only, no deletion')
    for name,events in logs.items():write(out/(name+'_audit.csv'),events,['record','field','raw','reason'])
    return {k:len(v) for k,v in logs.items()}

def clean(rows,cfg,out,report):
    defs=cfg["fields"]
    conversion = {k:numeric_rule(k,v) for k,v in defs.items() if v["type"]=="number"}
    need(set(defs)<=set(rows[0]),"dictionary names not found")
    key=cfg.get('key',[])
    policy=cfg['duplicates']
    need(policy in ['keep','drop_exact','drop_by_key'],'declare duplicates')
    need(set(key)<=set(defs) and (key or policy!='drop_by_key'),'invalid identity key')
    need('_record' not in defs,'_record reserved')
    issues=[]
    def note(i,k,why,act):
        issues.append(dict(record=i,field=k,raw=rows[i-1].get(k),reason=why,action=act))
    result=[]
    seen={}
    ids={}
    conflicts=[]
    for i,row in enumerate(rows,1):
        rec={'_record':i}
        for k,f in defs.items():
            val=row[k]
            z=str(val).strip()
            if val is None or z in f.get("missing",cfg.get("missing",[""])):
                rec[k]=None
                note(i,k,'missing','set null')
                continue
            typ=f['type']
            need(typ in ['number','text','date','category'],'unknown field type')
            try:
                if typ=='number':
                    scale, offset, lo, hi = conversion[k]
                    with localcontext() as context:
                        context.prec = 100
                        context.traps[Inexact] = True
                        physical = decimal(z) * scale + offset
                    if (lo is not None and physical < lo) or (hi is not None and physical > hi):
                        note(i,k,'outside dictionary range','set null')
                        rec[k]=None
                        continue
                    z=float(physical)
                    if not np.isfinite(z) or (physical != 0 and z == 0):
                        raise ValueError
                elif typ=='date':z=datetime.datetime.strptime(z,f['format']).date().isoformat()
                elif typ=='category':
                    z=f.get('map',{}).get(z,z)
                    if 'levels' in f and z not in f['levels']:raise ValueError
            except (ValueError,OverflowError,InvalidOperation):
                note(i,k,'invalid type or level','set null')
                z=None
            rec[k]=z
        rawtuple=signature(row)
        identity=tuple(rec[k] for k in key)
        if key and None in identity:
            conflicts.append(i)
            note(i,'*','incomplete key','review')
        if key and None not in identity and identity in ids:
            first=ids[identity]
            if rawtuple!=signature(rows[first-1]):
                conflicts.extend([first,i])
                note(i,'*','key conflict with '+str(first),'review')
        if key:ids.setdefault(identity,i)
        if rawtuple in seen:
            drop=policy=='drop_exact' or (policy=='drop_by_key' and None not in identity)
            note(i,'*','raw duplicate of '+str(seen[rawtuple]),'exclude' if drop else 'retain')
            if drop:continue
        seen.setdefault(rawtuple,i)
        result.append(rec)
    write(out/'events.csv',issues,['record','field','raw','reason','action'])
    write(out/'clean.csv',result,['_record']+list(defs))
    report.update(events=dict(Counter(i['reason'] for i in issues)),n_raw=len(rows),n_clean=len(result),
                  excluded_duplicates=len(rows)-len(result),key_review=sorted(set(conflicts)),
                  profile={k:dict(null=sum(r[k] is None for r in result),
                                  unique=len({r[k] for r in result if r[k] is not None}),
                                  counts=dict(Counter(r[k] for r in result if r[k] is not None)) if f['type']=='category' else None)
                           for k,f in defs.items()})
    if conflicts:report['alerts'].append("identity key missing or conflict; review events before inference")
    return result

def array(rs,k):
    return np.array([r[k] for r in rs],dtype=float)

def crosscheck(parts,y,descriptive):
    """Check row selection, counts, means and sample SD via separate SQL aggregates."""
    with closing(sqlite3.connect(':memory:')) as c:
        c.execute("CREATE TABLE used (rec INTEGER PRIMARY KEY, idx INTEGER, val REAL)")
        c.executemany("INSERT INTO used VALUES(?,?,?)",
                      [(row['_record'],i,row[y]) for i,p in enumerate(parts) for row in p])
        query="""WITH origins AS (SELECT idx, MIN(val) AS zero FROM used GROUP BY idx),
shifted AS (SELECT idx, zero, val-zero AS x FROM used JOIN origins USING(idx)),
means AS (SELECT idx, AVG(x) AS m FROM shifted GROUP BY idx)
SELECT idx, COUNT(*), zero+m, SUM((x-m)*(x-m))/NULLIF(COUNT(*)-1,0)
FROM shifted JOIN means USING(idx) GROUP BY idx ORDER BY idx"""
        data=c.execute(query).fetchall()
        need(len(data)==len(parts),'SQL cross-check: group count')
        for i,n,mean,var in data:
            z=descriptive[i]
            need(n==z['n'] and np.isclose(mean,z['mean'],atol=1e-10,rtol=1e-9),'SQL cross-check: n/mean')
            if n>1:need(np.isclose(np.sqrt(var),z['sd'],atol=1e-10,rtol=1e-9),'SQL cross-check: SD')
        return dict(table='in-memory clean analysis rows: rec, zero-based order index, y',sql=query,
                    columns=['group_index','n','mean','sample_variance'],rows=data,passed=True)

def plot(path,xs,labels,unit,assoc,xunit,paired_design=False):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    fig,ax=plt.subplots(figsize=(7.2,4.6),constrained_layout=True)
    if paired_design:
        left,right=xs
        need(len(left)==len(right),'unmatched pair plot')
        if len(left)<=80:
            ax.plot([0,1],np.vstack([left,right]),color='#526e82',lw=1,alpha=.42)
            for i,v in enumerate(xs):
                ax.scatter([i]*len(v),v,s=18,alpha=.72,color=['#005f73','#a94920'][i],zorder=3)
            ax.set_xticks([0,1])
            ax.set_xticklabels(labels)
            ax.set_xlim(-.25,1.25)
            ax.set_title(f'{len(left)} matched pairs',loc='left')
        else:
            ax.hist(left-right,bins='auto',color='#05668d')
            ax.axvline(0,color='#a94920',ls='--')
            ax.set_xlabel(str(labels[0])+' − '+str(labels[1])+' · '+unit)
            ax.set_ylabel('Pairs')
    elif assoc:
        ax.scatter(*xs,s=15,alpha=.58,color='#05668d')
        ax.set_xlabel(xunit)
    elif len(xs)==1:
        ax.hist(xs[0],bins='auto',color='#05668d',edgecolor='white')
        ax.set_xlabel(unit)
        ax.set_ylabel('Count')
    else:
        ax.boxplot(xs,showfliers=False,medianprops=dict(color='#c33',linewidth=2))
        rng=np.random.default_rng(0)
        for i,x in enumerate(xs,1):
            ax.scatter(i+rng.uniform(-.14,.14,len(x)),x,s=10,alpha=.42,color='#05668d')
        ax.set_xticks(range(1,len(labels)+1))
        ax.set_xticklabels([str(k)+' (n='+str(len(x))+')' for k,x in zip(labels,xs)],rotation=12)
    if len(xs)>1 and not (paired_design and len(xs[0])>80):ax.set_ylabel(unit)
    ax.grid(axis='y',alpha=.18)
    fig.savefig(path,dpi=170)
    plt.close(fig)
    return matplotlib.__version__

def analyze(rows,j,cfg,a,b,rng,out,index,locked,r):
    from inference import design_guard,check_units
    design_guard(j,cfg)
    need(not any(k in j for k in ('controls','covariates','adjust_for','confounders','adjustment')),
         'use test=adjusted_ols and adjust for covariates, not an unadjusted test')
    if j.get('test')=='adjusted_ols':
        from adjusted import adjusted_job
        return adjusted_job(rows,j,cfg,a,out,index,locked,r,crosscheck)
    need('adjust' not in j,'adjust cannot be ignored. Choose adjusted_ols or omit adjust')
    if j.get('test')=='fisher':
        return binary_job(rows,j,cfg,a,out,index,locked,r)
    defs=cfg['fields']
    y=j['y']
    g=j.get('group')
    x=j.get('x')
    pid=j.get('pair')
    need(not (x and g) and (not pid or g),'choose x or group, pair requires group')
    for k in [y]+([x] if x else []):
        need(defs[k]['type']=='number' and defs[k].get('unit') not in [None,'','?','unknown'],'verify numeric field and unit '+k)
    unit=y+' ['+defs[y]['unit']+']'
    levels=j['order'] if g else ['All']
    need(len(set(levels))==len(levels) and len(levels)>0,'invalid comparison order')
    relevant=[v for v in [y,x,g,pid] if v]
    outside=[row['_record'] for row in rows if g and row[g]!=None and row[g] not in levels]
    blocked=set(outside)
    missing=[row['_record'] for row in rows if row['_record'] not in blocked and any(row[k] is None for k in relevant)]
    blocked.update(missing)
    eligible=[row for row in rows if row['_record'] not in blocked]
    scope=set(outside)
    r['loss_by_field']={k:sum(row[k] is None for row in rows if row['_record'] not in scope)
                        for k in relevant}
    parts=[[row for row in eligible if not g or row[g]==lev] for lev in levels]
    unpaired=[]
    if pid:
        need(len(levels)==2,'pair needs two levels')
        d=[{row[pid]:row for row in part} for part in parts]
        need(all(len(e)==len(part) for e,part in zip(d,parts)),'multiple visits at same condition')
        keys=sorted(set(d[0])&set(d[1]))
        unpaired=[row['_record'] for row in eligible if row[pid] not in keys]
        parts=[[e[k] for k in keys] for e in d]
    r.update(unit=unit,order=levels,outside=outside,missing=missing,unpaired=unpaired,
             n_used=sum(map(len,parts)),used=[[rr['_record'] for rr in p] for p in parts])
    if x:r['x_unit']=x+' ['+defs[x]['unit']+']'
    arrays=[array(p,y) for p in parts]
    r['descriptive']=[describe(v,a) for v in arrays]
    if x:
        arrays=[array(parts[0],x),arrays[0]]
        r['x_summary']=describe(arrays[0],a)
    r['flags']=[]
    for v,p,k in zip(arrays,[parts[0],parts[0]] if x else parts,[x,y] if x else [y]*len(parts)):
        if not len(v):continue
        origin=float(v[0])
        q1,q3=np.percentile(v-origin,[25,75])
        lo,hi=q1-1.5*(q3-q1),q3+1.5*(q3-q1)
        flags=[rr['_record'] for rr in p if rr[k]-origin<lo or rr[k]-origin>hi]
        r['flags'].append(dict(field=k,fences=[lo+origin,hi+origin],records=flags,action='retained'))
    need(all(len(v)>0 for v in arrays),'empty analysis group')
    check_units(parts,j,cfg,r)
    r['sql_check']=crosscheck(parts,y,r['descriptive'])
    try:
        r['matplotlib']=plot(out/('plot_%02d.png'%index),arrays,levels,unit,bool(x),r.get('x_unit'),bool(pid))
        if pid: r['paired_plot']='connections' if len(arrays[0])<=80 else 'difference_histogram'
    except Exception as e:r['plot_error']=str(e)
    if j['test']=='describe':return
    need(not locked,'source or key conflict; descriptive only')
    need((len(missing)+len(unpaired))/(len(rows)-len(outside))<=cfg.get('max_loss',.4),'complete-case loss above plan limit')
    def infer(v,b):
        if x:return association(*v,a,b,rng,j['test'],j.get('spearman_p','auto'),j.get('permutations',9999))
        if pid:
            modes={'paired':'t','paired_rank':'rank','paired_auto':'auto'}
            need(j['test'] in modes,'paired design requires paired, paired_rank or paired_auto')
            return paired(*v,a,b,rng,modes[j['test']])
        return groups(v,levels,j['test'],a,b,rng,cfg.get('correction','holm'))
    minimum=4 if x else 3 if j['test'] in ('auto','paired_auto') else 2
    units=['complete observations'] if x else ['complete pairs'] if pid else levels
    short=[dict(unit=str(label),n=len(v),minimum=minimum)
           for label,v in zip(units,arrays) if len(v)<minimum]
    if short:
        reason='Insufficient observations for '+j['test']+': '+', '.join(
            '{unit} n={n}, minimum {minimum}'.format(**item) for item in short)
    elif (pid and j['test'] in ('paired','paired_auto','paired_rank') and np.ptp(arrays[0]-arrays[1])==0 and (j['test']!='paired_rank' or arrays[0][0]==arrays[1][0])):
        reason='No variation in paired differences'
    elif x and j['test'] in ('pearson','spearman') and any(np.ptp(v)==0 for v in arrays):
        reason='Correlation undefined for a constant variable'
    elif g and not pid and j['test'] in ('welch','pooled','rank','auto') and any(np.ptp(v)==0 for v in arrays) and (j['test']!='rank' or np.ptp(np.concatenate(arrays))==0):
        reason='Constant group. Review precision and design before inference'
    else:reason=None
    if reason:
        r['unavailable']=dict(reason=reason,test=j['test'],stat=None,p=None,df=None,ci=None,
                              zero_variance=[i for i,v in enumerate(arrays) if len(v)>1 and np.ptp(v)==0])
        if short:r['unavailable']['insufficient']=short
        raise ValueError(reason)
    r['result']=infer(arrays,b)
    if pid:
        r['result'].update(order=levels,n_pairs=len(arrays[0]))
    if any(i['records'] for i in r['flags']):
        masks=[]
        for part,f in zip([parts[0],parts[0]] if x else parts,r['flags']):
            excluded=set(f['records'])
            masks.append(np.asarray([rr['_record'] not in excluded for rr in part]))
        if pid or x:masks=[masks[0]&masks[1]]*2
        vs=[v[m] for v,m in zip(arrays,masks)]
        r['sensitivity_n']=list(map(len,vs))
        try:r['sensitivity_without_flags']=infer(vs,min(500,b))
        except Exception as e:r['sensitivity_error']=str(e)

def run(plan,out):
    out.mkdir(parents=True,exist_ok=False)
    r=dict(status='partial',alerts=[],jobs=[],python=platform.python_version(),numpy=np.__version__,
           scipy=scipy.__version__,sqlite=sqlite3.sqlite_version,implementation='1.7.0')
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('default')
        try:
            cfg=json.loads(plan.read_text(encoding='utf-8-sig'))
            need(not cfg.get('review_required') and cfg.get('case_id') is not None,'review starter plan and confirm case ID before analysis')
            r['case_id']=cfg['case_id']
            r['plan']=cfg
            a=cfg.get('alpha',.05)
            b=cfg.get('bootstrap',2000)
            seed=cfg.get('seed',1729)
            corr=cfg.get('correction','holm')
            need(0<a<1 and type(b) is int and 200<=b<=50000,'alpha/draws invalid')
            need(type(cfg.get('max_loss',.4)) in (int,float) and 0<=cfg.get('max_loss',.4)<=1,'max_loss must be between zero and one')
            need(corr in ('holm','bonferroni','bh'),'correction must be holm, bonferroni or bh')
            r.update(alpha=a,bootstrap=b,seed=seed,correction=corr)
            need(cfg['evidence'] and cfg['design'],'cite dictionary and design')
            for f in ['run.py','inference.py','inspect_case.py','interpretation.py','proportions.py','adjusted.py']:shutil.copyfile(Path(__file__).with_name(f),out/f)
            replay=cfg.copy()
            for name in ['source','mirror']:
                if name not in cfg:continue
                item=cfg[name]
                src=plan.parent/item['path']
                target=out/(name+src.suffix)
                snapshot_method=snapshot(src,target,item)
                replay[name]=dict(item,path=target.name)
                data,r[name]=read(target,item.get('table'),item)
                r[name]['snapshot_method']=snapshot_method
                if name=='source':rows=data
                else:
                    r['comparison']=reconcile(rows,data,item['map'],cfg)
                    if not r['comparison']['match']:r['alerts'].append('mirror differs: check fields and provenance')
                    if set(cfg["fields"])-set(item['map']):
                        r['alerts'].append('analysis fields not covered by mirror.map')
            save(out/'replay.json',replay)
            save(out/'raw.json',rows)
            r['before_cleaning']=raw_audit(rows,cfg,out)
            clean_rows=clean(rows,cfg,out,r)
            r['numeric_profile']={k:describe(array([v for v in clean_rows if v[k] is not None],k),a)
                                  for k,spec in cfg['fields'].items() if spec['type']=='number' and spec.get('unit') not in [None,'','?','unknown']}
            save(out/'analysis.json',r)
            locked=bool(r['alerts'])
            need(cfg['jobs'],'missing jobs')
            for i,j in enumerate(cfg['jobs'],1):
                job=dict(index=i,spec=j)
                r['jobs'].append(job)
                try:
                    analyze(clean_rows,j,cfg,a,b,np.random.default_rng(seed+i),out,i,locked,job)
                    if 'plot_error' in job:r['alerts'].append('plot failed: job '+str(i))
                except Exception as e:
                    job['error']=str(e)
                    r['alerts'].append('job '+str(i)+' blocked: '+str(e))
                save(out/'analysis.json',r)
            family=[job.get('result',{}) for job in r['jobs'] if job['spec'].get('test')!='describe']
            holm(family,corr)
            for z in family:
                if z and (z.get('p') is None or not np.isfinite(z['p'])):
                    r['alerts'].append(z.get('limitation','undefined p, check data'))
                elif z.get('p')==0:
                    z['p_note']='At floating-point precision limit. Do not report as exact zero.'
            r['status']='partial' if r['alerts'] else 'computed'
        except Exception as e:
            r['alerts'].append(type(e).__name__+': '+str(e))
            r['status']='failed'
            (out/'failure.log').write_text(traceback.format_exc(),encoding='utf8')
        r['warnings']=sorted(set(str(w.message) for w in caught))
        save(out/'analysis.json',r)
        if r['status']!='failed':
            write_report(out)
        save(out/'manifest.json',{p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file()})
    return safe(r)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    r=run(args.plan,args.out)
    print(r['status'],r['alerts'])
    sys.exit(0 if r['status']=='computed' else 2)
