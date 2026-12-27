"""Review one analysis against its original plan and inputs, without running archived scripts."""
import argparse,csv,json,tempfile,statistics,math
from pathlib import Path
import numpy as np
from scipy import stats
from inspect_case import sha
from run import run


def require(condition,reason):
    if not condition:raise ValueError(reason)


def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def verify_deletions(model,x,y,alpha):
    from scipy.stats import rankdata
    diag=model.get('leave_one_out')
    if len(x)+len(y)>400:
        require(diag and diag.get('limitation'),'missing sensitivity limit')
        return
    kind=model['test']
    def calc(a,b):
        n,m=len(a),len(b)
        if kind=='Mann-Whitney U':
            U=sum(rankdata(np.r_[a,b])[:n])-n*(n+1)/2
            effect=2*U/(n*m)-1
            p=stats.mannwhitneyu(b,a,alternative='two-sided').pvalue if min(n,m)>=2 and np.ptp(np.r_[a,b]) else None
            return effect,p
        origin=a[0]
        delta=statistics.mean(a-origin)-statistics.mean(b-origin)
        if min(n,m)<2:return delta,None
        u,v=statistics.variance(a-origin),statistics.variance(b-origin)
        if u+v==0:return delta,None
        if kind=='pooled t':
            df=n+m-2
            se2=((n-1)*u+(m-1)*v)/df*(1/n+1/m)
        else:
            se2=u/n+v/m
            df=se2**2/((u/n)**2/(n-1)+(v/m)**2/(m-1))
        return delta,2*stats.t.sf(abs(delta)/math.sqrt(se2),df)
    effect,_=calc(x,y)
    require(np.isclose(effect,model['estimate']),'wrong effect')
    vals=[calc(x[np.arange(len(x))!=i],y) for i in range(len(x))]
    vals.extend(calc(x,y[np.arange(len(y))!=j]) for j in range(len(y)))
    est=[t for t,_ in vals]
    ps=[p for _,p in vals if p is not None and np.isfinite(p)]
    require(diag and diag['n_dropped']==len(vals) and diag['p_valid']==len(ps),'deletion coverage')
    require(np.allclose(diag['estimate_range'],[min(est),max(est)]) and
            np.isclose(diag['max_abs_estimate_shift'],max(abs(v-effect) for v in est)),'wrong sensitivity')
    require(np.allclose(diag['p_range'],[min(ps),max(ps)]) if ps else diag['p_range'] is None,'wrong deletion p')
    expected=bool(min(ps)<=alpha<max(ps)) if len(ps)==len(vals) else None
    require(diag['p_changes_sign'] is expected,'wrong sensitivity status')


def verify_rank_p(m,x,y):
    import itertools
    perm=m.get('permutation')
    if not perm:
        expected=stats.spearmanr(x,y)[1]
        if abs(m['estimate'])>=1-8*np.finfo(float).eps:require(m['p'] is None,'boundary')
        else:require(np.isclose(m['p'],expected),'Spearman asymptotic p')
        return
    pairs=sorted(zip(x,y))
    u,v=[np.rint(2*(stats.rankdata(col)-(len(x)+1)/2)).astype('int64') for col in zip(*pairs)]
    target=abs(int(np.sum(u*v)))
    n=perm['draws']
    if perm['method']=='exact':
        require(len(x)<=9 and n==math.factorial(len(x)),'invalid permutation count')
        hits=sum(abs(sum(a*b for a,b in zip(u.tolist(),p)))>=target for p in itertools.permutations(v.tolist()))
        expected=hits/n
    else:
        require(perm['method']=='monte_carlo' and 999<=n<=1000000 and n*len(x)<=100000000,'permutation scope')
        rand=np.random.default_rng(perm['seed'])
        hits=sum(abs(int(np.sum(u*v[rand.permutation(len(x))])))>=target for _ in range(n))
        expected=(hits+1)/(n+1)
    require(perm['extreme']==hits and m['p']==perm['p']==expected,'Spearman permutation count or p')


def check_model(job,rows,fields,alpha=.05):
    """Use independent SciPy tests and a direct HC3 sandwich calculation."""
    model=job.get('result')
    if not model:return None
    spec=job['spec']
    groups=[[rows[i] for i in ids] for ids in job['used']]
    if model.get('effect')=='proportion_difference':return None
    samples=[np.array([float(r[spec['y']]) for r in g]) for g in groups]
    def close(actual,reference):
        require(np.isclose(actual,reference,rtol=1e-7,atol=1e-11),'numerical disagreement at job '+str(job['index']))
    def limits(actual,expected):
        require(isinstance(actual,(list,tuple)) and len(actual)==2 and actual[0]<=actual[1],
                'missing or reversed interval at job '+str(job['index']))
        for x,y in zip(actual,expected):close(x,y)
    def t_limits(actual,point,se,df):
        half=stats.t.isf(alpha/2,df)*se
        limits(actual,[point-half,point+half])
    for array,d in zip(samples,job['descriptive']):
        require(len(array)==d['n'],'group size')
        close(statistics.mean(array),d['mean'])
        if len(array)>1:close(statistics.stdev(array),d['sd'])
    kind=model['test']
    if kind in ('welch t','pooled t','Mann-Whitney U'):
        verify_deletions(model,*samples,alpha)
        if kind=='Mann-Whitney U':
            u,p=stats.mannwhitneyu(*samples,alternative='two-sided')
            close(model['p'],p)
            close(model['stat'],u)
            close(model['estimate'],2*u/(len(samples[0])*len(samples[1]))-1)
            return kind
    if kind in ('welch t','pooled t'):
        a,b=samples
        offset=a[0]
        effect=statistics.mean(a-offset)-statistics.mean(b-offset)
        close(model['estimate'],effect)
        n,m=len(a),len(b)
        va,vb=statistics.variance(a-offset),statistics.variance(b-offset)
        d=n+m-2
        pooled=((n-1)*va+(m-1)*vb)/d
        if kind=='welch t':
            se=math.hypot(math.sqrt(va/n),math.sqrt(vb/m))
            p1=(va/n)/(se*se)
            df=1/(p1**2/(n-1)+(1-p1)**2/(m-1))
        else:
            se=math.sqrt(pooled*(1/n+1/m))
            df=d
        close(model['se'],se)
        close(model['df'],df)
        t_limits(model['ci'],effect,se,df)
        correction=math.exp(math.lgamma(d/2)-math.lgamma((d-1)/2))/math.sqrt(d/2)
        close(model['hedges_g'],effect*correction/math.sqrt(pooled))
        t,p=stats.ttest_ind(a-offset,b-offset,equal_var=kind=='pooled t')
        close(model['stat'],t)
        close(model['p'],p)
    elif kind=='Wilcoxon signed-rank':
        from collections import Counter
        key=spec['pair']
        require([r[key] for r in groups[0]]==[r[key] for r in groups[1]],'pair IDs')
        d=samples[0]-samples[1]
        require(model['order']==spec['order'] and model['n_pairs']==len(d),'pair direction or denominator')
        counts=Counter(abs(x) for x in d if x)
        ranks={}
        n=0
        for x in sorted(counts):
            ranks[x]=2*n+counts[x]+1
            n+=counts[x]
        pos=sum(ranks[x] for x in d if x>0)
        neg=sum(ranks[-x] for x in d if x<0)
        close(model['stat'],min(pos,neg)/2)
        meta=model['signed_rank']
        require(model['zeros_dropped']==len(d)-n and meta['nonzero']==n and
                meta['tied_excess']==n-len(counts),'rank denominator or ties')
        if n<=64:
            # Independent grouped convolution over positive/negative signs, including multiplicity.
            sums={0:1}
            for x,m in counts.items():
                following=Counter()
                for k in range(m+1):
                    offset=(2*k-m)*ranks[x]
                    weight=math.comb(m,k)
                    for value,mass in sums.items():following[value+offset]+=mass*weight
                sums=following
            p=sum(mass for value,mass in sums.items() if abs(value)>=abs(pos-neg))/(2**n)
            method='exact_signed_ranks'
        elif len(counts)==1:
            p=stats.binomtest(int(np.sum(d>0)),n,.5).pvalue
            method='exact_equal_ranks'
        else:
            scale=math.sqrt(sum(counts[x]*v*v for x,v in ranks.items()))
            p=2*stats.norm.sf(abs(pos-neg)/scale)
            method='normal_tie_corrected'
        require(meta['method']==method and meta['alternative']=='two-sided','signed-rank calibration')
        close(model['p'],p)
        if len(d)<=500:
            close(model['estimate'],statistics.median((x+y)/2 for i,x in enumerate(d) for y in d[i:]))
        check=model['sign_test']
        require(check['n']==n and check['positive']==int(np.sum(d>0)) and check['negative']==int(np.sum(d<0)),
                'sign test denominator')
        close(check['p'],stats.binomtest(check['positive'],n,.5).pvalue)
    elif kind=='paired t':
        a,b=samples
        key=spec['pair']
        require([r[key] for r in groups[0]]==[r[key] for r in groups[1]],'pair IDs')
        require(model['order']==spec['order'] and model['n_pairs']==len(a),'pair direction or denominator')
        d=a-b
        n=len(d)
        avg=statistics.mean(d)
        se=statistics.stdev(d)/math.sqrt(n)
        t=avg/se
        close(model['estimate'],avg)
        close(model['df'],n-1)
        close(model['stat'],t)
        close(model['p'],2*stats.t.sf(abs(t),n-1))
        close(model['dz'],t/math.sqrt(n))
        margin=stats.t.isf(alpha/2,n-1)*se
        for v,w in zip(model['ci'],[avg-margin,avg+margin]):close(v,w)
    elif kind in ('welch ANOVA F','pooled ANOVA F'):
        parts=[v-samples[0][0] for v in samples]
        k=len(parts)
        if kind=='pooled ANOVA F':
            f,p=stats.f_oneway(*parts)
            df2=sum(map(len,parts))-k
        else:
            n=np.array(list(map(len,parts)))
            w=n/np.array([statistics.variance(v) for v in parts])
            means=[statistics.mean(v) for v in parts]
            # Weighted scatter from pairwise differences, independent of the grand mean.
            between=sum(w[i]*w[j]*(means[i]-means[j])**2 for i in range(k) for j in range(i))/sum(w)
            df2=(k*k-1)/(3*sum((1-w/sum(w))**2/(n-1)))
            f=between/(k-1)/(1+2*(k-2)/(3*df2))
            p=stats.f.sf(f,k-1,df2)
        close(model['stat'],f)
        close(model['p'],p)
        close(model['df'][0],k-1)
        close(model['df'][1],df2)
    elif kind.startswith('Spearman '):
        x=np.array([float(r[spec['x']]) for r in groups[0]])
        r=stats.pearsonr(stats.rankdata(x),stats.rankdata(samples[0]))[0]
        close(model['estimate'],r)
        verify_rank_p(model,x,samples[0])
        return 'Spearman coefficient and p'
    elif kind=='Pearson':
        x=np.array([float(r[spec['x']]) for r in groups[0]])
        y=samples[0]
        fit=stats.linregress(x-x[0],y-y[0])
        close(model['estimate'],fit.rvalue)
        close(model['OLS']['slope'],fit.slope)
        close(model['OLS']['R2'],fit.rvalue**2)
        close(model['df'],len(x)-2)
        if model.get('p') is not None:
            close(model['p'],stats.pearsonr(x-x[0],y-y[0])[1])
            t_limits(model['OLS']['slope_ci'],fit.slope,fit.stderr,len(x)-2)
            r=fit.rvalue
            shift=stats.norm.isf(alpha/2)/math.sqrt(len(x)-3)
            limits(model['ci'],[math.tanh(math.atanh(r)+sign*shift) for sign in (-1,1)])
        else:
            require(abs(fit.rvalue)>1-1e-12 and model.get('ci') is None and model['OLS']['slope_ci'] is None,
                    'missing correlation inference on nondegenerate input')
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
        df=len(y)-X.shape[1]
        effect=beta[1]/norm[1]
        close(model['p'],2*stats.t.sf(abs(effect/stderr),df))
        close(model['stat'],effect/stderr)
        close(model['df'],df)
        t_limits(model['ci'],effect,stderr,df)
        centered_y=y-statistics.mean(y)
        resid=y-X@beta
        rsq=1-(resid@resid)/(centered_y@centered_y)
        close(model['R2'],rsq)
        close(model['adjusted_R2'],1-(1-rsq)*(len(y)-1)/df)
        close(model['max_leverage'],max(h))
        raw=np.asarray(vectors[1])
        crude=stats.linregress(raw,y).slope
        close(model['crude_slope'],crude)
        require(model['sign_reversal']==bool(effect*crude<0),'incorrect adjustment direction')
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
        independent=[check_model(j,rows,actual['plan']['fields'],actual['alpha']) for j in actual['jobs'] if j.get('result')]
    return dict(status=actual['status'],jobs_replayed=len(actual['jobs']),
                separate_formula_checks=[v for v in independent if v])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    print(json.dumps(verify(args.plan,args.folder)))
