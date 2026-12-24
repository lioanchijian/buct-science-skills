"""Review one analysis against its original plan and inputs, without running archived scripts."""
import argparse,csv,json,tempfile
from pathlib import Path
import numpy as np
from scipy import stats
from inspect_case import sha
from run import run


def require(condition,reason):
    if not condition:raise ValueError(reason)


def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def check_model(job,rows,fields):
    """Use independent SciPy tests and a direct HC3 sandwich calculation."""
    model=job.get('result')
    if not model:return None
    spec=job['spec']
    groups=[[rows[i] for i in ids] for ids in job['used']]
    if model.get('effect')=='proportion_difference':return None
    samples=[np.array([float(r[spec['y']]) for r in g]) for g in groups]
    def close(actual,reference):
        require(np.isclose(actual,reference,rtol=1e-7,atol=1e-11),'numerical disagreement at job '+str(job['index']))
    for array,d in zip(samples,job['descriptive']):
        require(len(array)==d['n'],'group size')
        close(np.mean(array),d['mean'])
    kind=model['test']
    if kind in ('welch t','pooled t'):
        a,b=samples
        close(model['estimate'],np.mean(a)-np.mean(b))
        offset=a[0]
        t,p=stats.ttest_ind(a-offset,b-offset,equal_var=kind=='pooled t')
        close(model['stat'],t)
        close(model['p'],p)
    elif kind=='Pearson':
        x=np.array([float(r[spec['x']]) for r in groups[0]])
        y=samples[0]
        fit=stats.linregress(x-x[0],y-y[0])
        close(model['estimate'],fit.rvalue)
        close(model['OLS']['slope'],fit.slope)
    elif kind=='Adjusted OLS (HC3)':
        vectors=[np.ones(len(groups[0]))]
        for k in [spec['x'],*spec['adjust']]:
            raw=[r[k] for r in groups[0]]
            if fields[k]['type']=='category':
                vectors.extend([[float(v==str(c)) for v in raw] for c in fields[k]['levels'][1:]])
            else:
                col=np.asarray(raw,dtype=float)
                vectors.append(col-col[0])
        X=np.column_stack(vectors)
        norm=np.linalg.norm(X,axis=0)
        X=X/norm
        y=samples[0]-samples[0][0]
        inv=np.linalg.pinv(X)
        beta=inv@y
        h=np.einsum('ij,ji->i',X,inv)
        stderr=np.sqrt(np.sum((inv[1]*(y-X@beta)/(1-h))**2))/norm[1]
        close(model['estimate'],beta[1]/norm[1])
        close(model['se'],stderr)
        close(model['p'],2*stats.t.sf(abs(beta[1]/norm[1]/stderr),len(y)-X.shape[1]))
    else:return None
    return kind


def verify(plan,folder):
    manifest=load(folder/'manifest.json')
    require(set(manifest)=={p.name for p in folder.iterdir() if p.name!='manifest.json'},'inventory mismatch')
    for name,value in manifest.items():
        f=folder/name
        require(name==Path(name).name and not f.is_symlink() and f.is_file() and sha(f)==value,'digest mismatch '+name)
    actual=load(folder/'analysis.json')
    require(actual['plan']==load(plan),'original plan differs')
    require(actual['status'] in ('computed','partial'),'failed analysis')
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)/'recomputed'
        run(plan,out)
        expected=load(out/'analysis.json')
        # File headers of a fresh SQLite backup may differ even for identical rows.
        for key in ['source','mirror']:
            if actual['plan'].get(key,{}).get('table'):
                expected.get(key,{}).pop('sha256',None)
                actual.get(key,{}).pop('sha256',None)
        require(expected==actual,'recomputed analysis differs')
        for name in ['raw.json','events.csv','clean.csv','report.md','replay.json',
                     'missing_audit.csv','duplicate_audit.csv','outlier_audit.csv','mismatch_audit.csv']:
            require(sha(out/name)==sha(folder/name),'recomputed '+name+' differs')
        for path in out.glob('leverage_*.csv'):
            require(sha(path)==sha(folder/path.name),'influence diagnostics differ')
        with (out/'clean.csv').open(encoding='utf8',newline='') as f:
            rows={int(r['_record']):r for r in csv.DictReader(f)}
        independent=[check_model(j,rows,actual['plan']['fields']) for j in actual['jobs'] if j.get('result')]
    return dict(status=actual['status'],jobs_replayed=len(actual['jobs']),
                separate_formula_checks=[v for v in independent if v])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    print(json.dumps(verify(args.plan,args.folder)))
