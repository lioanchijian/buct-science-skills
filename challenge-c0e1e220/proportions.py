"""Unpaired binary observations only. Counts, conditional Fisher p and Newcombe difference interval."""
import csv, math, sqlite3
from contextlib import closing
from scipy import stats
from inference import need


def wilson(k,n,alpha):
    need(0<=k<=n and n>0 and 0<alpha<1,'bad binomial count or alpha')
    z=stats.norm.isf(alpha/2)
    p=k/n
    factor=1+z*z/n
    center=(p+z*z/(2*n))/factor
    half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/factor
    return [0. if k==0 else center-half,1. if k==n else center+half]


def fisher(table,names,alpha):
    """Newcombe method 10 using uncorrected Wilson intervals; no ad hoc cell additions."""
    need(len(table)==2 and all(len(row)==2 and sum(row)>0 and
         all(type(x) is int and x>=0 for x in row) for row in table),'two nonempty independent groups')
    (a,b),(c,d)=table
    need(a+c>0 and b+d>0,'no outcome variation: report observed rates only')
    p,q=a/(a+b),c/(c+d)
    lo1,hi1=wilson(a,a+b,alpha)
    lo2,hi2=wilson(c,c+d,alpha)
    diff=p-q
    ci=[diff-math.hypot(p-lo1,hi2-q),diff+math.hypot(hi1-p,q-lo2)]
    _,prob=stats.fisher_exact(table,alternative='two-sided')
    return dict(test='Fisher exact (two-sided, sample odds ratio)',stat=a*d/(b*c) if b*c else None,
                odds_ratio_state='finite' if b*c else 'infinite (zero denominator)',p=float(prob),
                table=table,order=names,effect='proportion_difference',estimate=diff,ci=ci,
                ci_method='Newcombe Wilson score, unpooled, no continuity correction',alpha=alpha)


def plot_rates(path,summary,alpha):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter
    fig,ax=plt.subplots(figsize=(7.2,3.5),constrained_layout=True)
    try:
        for i,row in enumerate(summary):
            lo,hi=row['ci']
            p=row['rate']
            ax.errorbar(p,1-i,xerr=[[p-lo],[hi-p]],fmt=('o','s')[i],color=('#005f73','#a94920')[i],
                        capsize=5,markersize=7,linewidth=1.8)
        ax.set_yticks([1,0])
        ax.set_yticklabels([f"{r['group']}   {r['events']}/{r['n']}" for r in summary])
        ax.set(xlim=(-.025,1.025),ylim=(-.55,1.55))
        ax.set_xticks([0,.2,.4,.6,.8,1])
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(axis='x',alpha=.24)
        ax.set_xlabel(f'Observed event proportion and {100*(1-alpha):g}% Wilson interval')
        ax.spines['right'].set_visible(False)
        ax.spines['top'].set_visible(False)
        fig.savefig(path,dpi=180)
    finally:
        plt.close(fig)
    return matplotlib.__version__


def binary_job(rows,spec,cfg,alpha,out,index,locked,job):
    g,y,levels,event=spec['group'],spec['y'],spec['order'],spec['event']
    need(not spec.get('pair') and not spec.get('x') and g!=y,'Fisher requires separate independent groups')
    need(isinstance(levels,list) and len(levels)==2 and len(set(levels))==2
         and all(type(v) is str and v for v in levels),'name two distinct groups in order')
    fields=cfg['fields']
    f=fields[y]
    labels=f.get('levels')
    need(fields[g]['type'] in ('category','text') and f['type']=='category'
         and isinstance(labels,list) and len(labels)==2 and len(set(labels))==2 and
         all(type(v) is str and v for v in labels) and event in labels,'declare both category labels and an event')
    key=cfg.get('key')
    need(key and y not in key and g not in key,'require independent unit identifiers, excluding outcome and group')
    outside=[r['_record'] for r in rows if r[g] is not None and r[g] not in levels]
    scope=[r for r in rows if r[g] in levels or r[g] is None]
    missing=[r['_record'] for r in scope if r[g] is None or r[y] is None]
    parts=[[r for r in scope if r[g]==name and r[y] is not None] for name in levels]
    used=[[r['_record'] for r in part] for part in parts]
    reports=[]
    for name,part in zip(levels,parts):
        n=len(part)
        k=sum(r[y]==event for r in part)
        reports.append(dict(group=name,n=n,events=k,non_events=n-k,rate=k/n if n else None,
                   missing=sum(r[g]==name and r[y] is None for r in scope),
                   ci=wilson(k,n,alpha) if n else None))
    job.update(unit=y+' = '+event,order=levels,event=event,used=used,n_used=sum(map(len,used)),
               outside=outside,missing=missing,unpaired=[],proportions=reports,
               loss_by_field={k:sum(r[k] is None for r in scope) for k in (g,y)})
    from inference import check_units
    check_units(parts,spec,cfg,job)
    table=[[r['events'],r['non_events']] for r in reports]
    with closing(sqlite3.connect(':memory:')) as db, (out/'clean.csv').open(encoding='utf8',newline='') as file:
        db.execute('CREATE TABLE tab (i INTEGER PRIMARY KEY, grp TEXT, y TEXT)')
        db.executemany('INSERT INTO tab VALUES(?,?,?)',((r['_record'],r[g],r[y]) for r in csv.DictReader(file)))
        actual=[[db.execute('SELECT count(*) FROM tab WHERE grp=? AND y=?',(name,z)).fetchone()[0]
                 for z in [event,next(t for t in labels if t!=event)]] for name in levels]
        ids=[[r[0] for r in db.execute('SELECT i FROM tab WHERE grp=? AND y IN (?,?) ORDER BY i',(name,*labels))]
             for name in levels]
        need(actual==table and ids==used,'SQLite counts or source rows disagree')
    job['sql_check']=dict(passed=True,table=actual,used=ids)
    need(all(row['n'] for row in reports),'empty binary analysis group')
    try: job['matplotlib']=plot_rates(out/('plot_%02d.png'%index),reports,alpha)
    except Exception as exc: job['plot_error']=str(exc)
    need(not locked,'source or identity conflict; observed rates only')
    identities=[tuple(row[k] for k in key) for row in scope]
    need(len(set(identities))==len(identities),'repeated observational unit; independent test blocked')
    need(len(missing)/len(scope)<=cfg.get('max_loss',.4),'complete-case loss above plan limit')
    job['result']=fisher(table,levels,alpha)
