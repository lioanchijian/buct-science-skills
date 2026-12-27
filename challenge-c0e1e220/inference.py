"""Independent groups, paired means, bivariate association. Two-sided."""
import itertools, math
import numpy as np
from scipy import stats as s
from scipy.special import gammaln

def need(condition,why):
    if not condition: raise ValueError(why)

def design_guard(job,cfg):
    """Stop unsupported design requests before fitting a different model."""
    if 'correction' in job:
        need(job['correction']==cfg.get('correction','holm'),
             'Set correction once at plan level. Per-job correction cannot override the hypothesis family.')
    if job.get('test')=='describe':return
    paired_test=job.get('test') in ('paired','paired_rank','paired_auto')
    pair=job.get('pair')
    if paired_test or pair:
        need(paired_test and isinstance(pair,str) and pair.strip() and pair in cfg.get('fields',{}),
             'paired design needs a declared pair ID and a paired test')
        need(pair not in (job.get('group'),job.get('y'),job.get('x')),
             'pair ID must be distinct from the exposure and measured outcome')
    for where in (cfg,job):
        if 'paired' in where:
            need(type(where['paired']) is bool and where['paired']==paired_test,
                 'paired flag conflicts with the design. Specify pair and a compatible test before analysis.')
        for key in ('pair_id','paired_id','matched_id'):
            if key in where:
                need(paired_test and where[key]==pair,
                     'pair identifier conflicts with the design. Use the documented pair field.')
        if where is cfg and 'pair' in cfg:
            need(paired_test and cfg['pair']==pair,'specify the same pair ID in each paired job')
        disallowed=('weights','weight','sample_weight','cluster','clusters','cluster_id','strata',
                    'stratify','random_effects','repeated_measures','offset','interaction','interactions',
                    'blocks','link','family','cov_type','covariance','time_series','random_intercept')
        active=[k for k in disallowed if k in where and where[k] not in (None,False,[],{})]
        need(not active,'unsupported design settings '+str(active)+'. Review analysis units and fit a matching model.')
        if 'alternative' in where:
            need(where['alternative'] in ('two-sided','two_sided','two.sided'),'only two-sided inference is implemented')
        if 'method' in where:
            need(where['method']==job.get('test'),'method conflicts with the selected test')
        if 'model' in where:
            need(where['model']==job.get('test'),'model conflicts with the selected test')
        if 'confidence_level' in where:
            need(math.isclose(float(where['confidence_level']),1-float(cfg.get('alpha',.05))),
                 'confidence level must agree with plan alpha')
    if 'alpha' in job:need(job['alpha']==cfg.get('alpha',.05),'per-job alpha conflicts with the declared family')
    if 'unit_id' in cfg and 'unit_id' in job:need(cfg['unit_id']==job['unit_id'],'conflicting unit identifiers')
    if 'unit_id' in cfg or 'unit_id' in job:
        key=job.get('unit_id',cfg.get('unit_id'))
        need(isinstance(key,str) and key in cfg['fields'],'name a real unit_id field')
        need(key not in (job.get('x'),job.get('y'),job.get('group')),'a measured variable is not its own unit ID')


def check_units(parts,job,cfg,report):
    """Use included observations only. A unique key is necessary, not proof of independence."""
    key=job.get('unit_id',cfg.get('unit_id'))
    if job.get('test')=='describe':return
    if not key:
        # A record key is not necessarily a subject identifier. Check only its
        # uniqueness, never silently choose an independent unit for inference.
        cols=cfg.get('key',[])
        if cols:
            seen={}
            for part in parts:
                for r in part:
                    identity=tuple(r.get(k) for k in cols)
                    need(all(v is not None and str(v).strip() for v in identity),'incomplete record key')
                    previous=seen.setdefault(identity,r['_record'])
                    need(previous==r['_record'],'repeated record key at rows '+str(previous)+' and '+str(r['_record'])+
                         '. Check duplicates, specify unit_id, or model paired or clustered data.')
            report['record_key_check']=dict(fields=list(cols),distinct=len(seen))
        return
    ids=[[r.get(key) for r in p] for p in parts]
    need(all(k is not None and str(k).strip() for row in ids for k in row),'missing independent unit identifier')
    if job.get('pair'):
        need(len(ids)==2 and ids[0]==ids[1] and len(set(ids[0]))==len(ids[0]),'unit_id does not identify independent pairs')
        count=len(ids[0])
    else:
        kept=[k for row in ids for k in row]
        need(len(set(kept))==len(kept),'repeated unit_id. Model paired or clustered units explicitly.')
        count=len(kept)
    report['unit_check']=dict(field=key,n=count,paired=bool(job.get('pair')))


CORRECTIONS=('holm','bonferroni','bh')
def holm(rows,method='holm'):
    """Family-wise (Holm, Bonferroni) or Benjamini-Hochberg adjusted p values."""
    if method not in CORRECTIONS: raise ValueError('unknown correction '+str(method))
    m=len(rows)
    good=sorted([r for r in rows if r.get("p") is not None and math.isfinite(r['p'])],key=lambda r:r['p'])
    if method=='bonferroni':
        for r in good: r['adjusted_p']=min(1.,r['p']*m)
    elif method=='holm':
        adj=0.
        for i,r in enumerate(good):
            adj=max(adj,min(1.,r['p']*(m-i)))
            r['adjusted_p']=adj
    else:
        adj=1.
        for i in range(len(good)-1,-1,-1):
            r=good[i]
            adj=min(adj,r['p']*m/(i+1))
            r['adjusted_p']=min(1.,adj)
    for r in good:
        r.update(family_size=m,correction=method)
        if method=='holm': r['holm']=r['adjusted_p']
        else: r.pop('holm',None)
    return good

def ci(est,se,df,alpha):
    d=s.t.ppf(1-alpha/2,df)*se
    return [est-d,est+d]

def describe(v,a):
    n=len(v)
    if n==0:return dict(n=0)
    v=np.asarray(v,dtype=float)
    origin=float(v[0])
    lo,hi=float(v.min()),float(v.max())
    v=v-origin
    q1,med,q3=np.percentile(v,[25,50,75])
    sd=np.std(v,ddof=1) if n>1 else None
    r=dict(n=n,mean=origin+np.mean(v),sd=sd,min=lo,q1=origin+q1,median=origin+med,q3=origin+q3,max=hi,iqr=q3-q1,
           mean_t_ci=[x+origin for x in ci(np.mean(v),sd/np.sqrt(n),n-1,a)] if n>1 and sd>0 else None,
           skew=s.skew(v,bias=False) if hi>lo and n>2 else None,
           excess_kurtosis=s.kurtosis(v,bias=False) if hi>lo and n>3 else None)
    if hi==lo:r['variation_note']='single observation' if n==1 else 'zero sample variance'
    if hi>lo and 3<=n<=5000:
        w,p=s.shapiro(v)
        r['shapiro']=dict(W=w,p=p)
    else:r['shapiro']=dict(skip='requires n 3..5000 and variation')
    return r

def boot(xs,fn,rng,b,a):
    # Each vector is an independent sample, a vector of paired differences,
    # or an index into intact pairs. Do not reorder two coordinates separately.
    xs=[np.sort(x) for x in xs]
    values=[]
    for _ in range(b):
        val=fn(*[rng.choice(x,len(x),replace=True) for x in xs])
        if math.isfinite(val): values.append(val)
    return dict(ci=np.quantile(values,[a/2,1-a/2]) if len(values)>=.9*b else None,
                valid=len(values),draws=b)

LOO_MAX=400
def _range(values):
    return [min(values),max(values)] if values else None

def _loo_contrast(x,y,mode,a):
    """Recompute the two-group estimate and p without each observation in turn."""
    m,n=len(x),len(y)
    if m+n>LOO_MAX or min(m,n)<2:
        return dict(estimate_range=None,p_range=None,p_valid=0,n_dropped=0,p_changes_sign=None,
                    limitation='Leave-one-out unavailable: size outside supported range.')
    effect=cliff if mode=='rank' else lambda u,v:float(np.mean(u)-np.mean(v))
    base=effect(x,y)
    est=[];pv=[]
    for side,drop in enumerate((x,y)):
        for i in range(len(drop)):
            rest=np.delete(drop,i)
            u,v=(x,rest) if side else (rest,y)
            est.append(float(effect(u,v)))
            if min(len(u),len(v))<2:continue
            if mode=='rank':
                if np.ptp(np.concatenate([u,v]))==0:continue
                p=s.mannwhitneyu(u,v,alternative='two-sided',method='auto').pvalue
            else:
                if not (np.ptp(u) or np.ptp(v)):continue
                p=s.ttest_ind(u,v,equal_var=(mode=='pooled')).pvalue
            if np.isfinite(p):pv.append(float(p))
    return dict(estimate_range=_range(est),p_range=_range(pv),p_valid=len(pv),
                p_changes_sign=bool(min(pv)<=a<max(pv)) if len(pv)==m+n else None,
                limitation=None if len(pv)==m+n else 'Incomplete p diagnostics. Fewer than two units or degenerate samples after deletion.',
                max_abs_estimate_shift=max(abs(e-base) for e in est),n_dropped=m+n)

def _loo_assoc(x,y,method,cap):
    n=len(x)
    if n>cap or n<5:return None
    xs=x-x[0];ys=y-y[0]
    est=[];pv=[]
    for i in range(n):
        xi=np.delete(xs,i);yi=np.delete(ys,i)
        if np.ptp(xi)==0 or np.ptp(yi)==0:continue
        if method=='pearson':
            r=float(np.corrcoef(xi,yi)[0,1])
            if abs(r)>=1-8*np.finfo(float).eps:continue
            dof=len(xi)-2
            p=float(2*s.t.sf(abs(r)*np.sqrt(dof/max(1e-300,1-r*r)),dof))
        else:
            r,p=s.spearmanr(xi,yi)
            r,p=float(r),float(p)
            if abs(r)>=1-8*np.finfo(float).eps:continue
        est.append(r);pv.append(p)
    if not est:return None
    return dict(estimate_range=_range(est),p_range=_range(pv),n_dropped=n)

def sign_ci(k,n,a):
    """Exact Clopper-Pearson interval for the sign proportion among non-ties."""
    if n<1:return None
    lo=0.0 if k==0 else float(s.beta.ppf(a/2,k,n-k+1))
    hi=1.0 if k==n else float(s.beta.ppf(1-a/2,k+1,n-k))
    return [lo,hi]

def hl_shift(d):
    d=np.asarray(d,dtype=float)
    w=np.add.outer(d,d)[np.triu_indices(len(d))]/2
    return float(np.median(w))

def g(x,y):
    d=len(x)+len(y)-2
    sd=np.sqrt(((len(x)-1)*np.var(x,ddof=1)+(len(y)-1)*np.var(y,ddof=1))/d)
    if not sd:return np.nan
    return np.exp(gammaln(d/2)-.5*np.log(d/2)-gammaln((d-1)/2))*(np.mean(x)-np.mean(y))/sd

def cliff(x,y):
    z=np.sort(y)
    return (np.searchsorted(z,x,'left').sum()+np.searchsorted(z,x,'right').sum())/(len(x)*len(y))-1

def eta(*xs):
    m=np.mean(np.concatenate(xs))
    total=sum(np.sum((v-m)**2) for v in xs)
    return sum(len(v)*(np.mean(v)-m)**2 for v in xs)/total if total else np.nan

def epsilon(*xs):
    allx=np.concatenate(xs)
    if np.ptp(allx)==0:return np.nan
    ranks=s.rankdata(allx)
    n=len(ranks)
    h=(12/(n*(n+1))*sum(t.sum()**2/len(t) for t in np.split(ranks,np.cumsum(list(map(len,xs)))[:-1]))-3*(n+1))/s.tiecorrect(ranks)
    return (h-len(xs)+1)/(n-len(xs))

def small_g_reference(x,y,alpha,sampled):
    """Weight unordered draws by their multinomial count. Only 2..5 units per arm."""
    def states(v):
        n=len(v)
        # Count each index separately, including when two subjects share a value.
        counts=np.array(list(itertools.combinations_with_replacement(range(n),n)))
        values=np.sort(v)[counts]
        weights=[]
        for row in counts:
            denom=math.prod(math.factorial(int(k)) for k in np.bincount(row))
            weights.append(math.factorial(n)//denom)
        center=values.mean(axis=1)
        ss=np.sum((values-center[:,None])**2,axis=1)
        ss[np.ptp(values,axis=1)==0]=0.
        return center,ss,np.asarray(weights,dtype=np.int64)
    m,n=len(x),len(y)
    need(2<=m<=5 and 2<=n<=5,'use a small-sample reference only for 2..5 units')
    u,su,c=states(x)
    v,sv,d=states(y)
    df=m+n-2
    correction=math.exp(gammaln(df/2)-.5*math.log(df/2)-gammaln((df-1)/2))
    sd=np.sqrt((su[:,None]+sv[None,:])/df)
    weights=c[:,None]*d[None,:]
    total=m**m*n**n
    need(int(weights.sum())==total,'bootstrap weight total')
    with np.errstate(divide='ignore',invalid='ignore'):
        effects=correction*(u[:,None]-v[None,:])/sd
    valid=(sd>0)&np.isfinite(effects)
    keep=int(weights[valid].sum())
    answer=dict(draws=total,valid=keep,ci=None,zero_disagreement=None,
                method='weighted empirical quantiles conditional on defined Hedges g')
    if keep<.9*total:return answer
    idx=np.argsort(effects[valid])
    estimates=effects[valid][idx]
    cumulative=np.cumsum(weights[valid][idx])
    answer['ci']=[float(estimates[np.searchsorted(cumulative,q*keep)]) for q in (alpha/2,1-alpha/2)]
    if sampled is not None:
        def includes_zero(ci):return bool(ci[0]<=0<=ci[1])
        answer['zero_disagreement']=includes_zero(sampled)!=includes_zero(answer['ci'])
    return answer

def contrast(x,y,mode,a,b,rng):
    m,n=len(x),len(y)
    # Subtract a shared working origin so large offsets do not erase spread.
    origin=float(np.min(x))
    x=np.asarray(x,dtype=float)-origin
    y=np.asarray(y,dtype=float)-origin
    delta=float(np.mean(x)-np.mean(y))
    vx,vy=x.var(ddof=1)/m,y.var(ddof=1)/n
    if mode=='rank':
        u,p=s.mannwhitneyu(x,y,alternative='two-sided',method='auto')
        result=dict(test='Mann-Whitney U',stat=float(u),p=float(p),effect='Cliff_delta',estimate=cliff(x,y),
                    bootstrap=boot([x,y],cliff,rng,b,a),mean_diff=delta)
    else:
        if mode=='pooled':
            df=m+n-2
            se=np.sqrt(((m-1)*m*vx+(n-1)*n*vy)/df*(1/m+1/n))
        else:
            df=(vx+vy)**2/(vx**2/(m-1)+vy**2/(n-1))
            se=np.sqrt(vx+vy)
        t=delta/se
        result=dict(test=mode+' t',stat=float(t),df=float(df),p=float(2*s.t.sf(abs(t),df)),
                    effect='mean_diff',estimate=delta,ci=[float(k) for k in ci(delta,se,df,a)],
                    se=float(se),hedges_g=g(x,y),g_bootstrap=boot([x,y],g,rng,b,a))
        if 2<=min(m,n) and max(m,n)<=5:
            ref=result['g_bootstrap']
            ref['enumerated']=small_g_reference(x,y,a,ref['ci'])
    loo=_loo_contrast(x,y,mode,a)
    if loo:result['leave_one_out']=loo
    return result

def groups(xs,names,mode,a,b,rng,correction='holm'):
    k=len(xs)
    n=np.array(list(map(len,xs)))
    need(k>=2 and min(n)>=2,"need >=2 groups with >=2 units each")
    origin=float(np.min(xs[0]))
    xs=[np.asarray(x,dtype=float)-origin for x in xs]
    var=np.array([x.var(ddof=1) for x in xs])
    need(min(var)>0 or (mode=='rank' and np.ptp(np.concatenate(xs))>0),
         "constant group requires a prespecified rank design and pooled variation")
    if any(np.ptp(np.abs(g-np.median(g)))>0 for g in xs):l,lp=s.levene(*xs,center='median')
    else:l,lp=None,None
    r=dict(levene_median=dict(F=l,df=[k-1,sum(n)-k],p=lp),order=names)
    if min(var)==0:r['limitation']='Prespecified rank comparison with ties. Require independent exchangeable units. Do not infer a pure location shift.'
    if mode=='auto':
        need(min(n)>=3,'automatic route needs n>=3 per group')
        risk=any((len(x)<30 and s.shapiro(x)[1]<a) or abs(s.skew(x,bias=False))>2 for x in xs)
        mode='rank' if risk else 'welch'
        r['route']='exploratory: marked skew or small non-normal sample' if risk else 'exploratory: heteroskedastic means'
    need(mode in ['welch','pooled','rank'],'unknown test')
    if k==2:
        r.update(contrast(*xs,mode,a,b,rng))
        return r
    if mode=='rank':
        stat,p=s.kruskal(*xs)
        r.update(test='Kruskal-Wallis H',stat=stat,p=p,df=k-1,effect='(H-k+1)/(N-k)',estimate=epsilon(*xs),
                 bootstrap=boot(xs,epsilon,rng,b,a))
    else:
        if mode=='pooled':
            stat,p=s.f_oneway(*xs)
            df2=sum(n)-k
        else:
            w=n/var
            mu=np.array([x.mean() for x in xs])
            q=np.sum((1-w/w.sum())**2/(n-1))/(k*k-1)
            stat=(w*(mu-np.average(mu,weights=w))**2).sum()/(k-1)/(1+2*(k-2)*q)
            df2=1/(3*q)
            p=s.f.sf(stat,k-1,df2)
        r.update(test=mode+' ANOVA F',stat=stat,p=p,df=[k-1,df2],effect='descriptive eta2',estimate=eta(*xs),
                 bootstrap=boot(xs,eta,rng,b,a))
    pairs=[]
    for i,j in itertools.combinations(range(k),2):
        if mode=='rank' and np.ptp(np.concatenate([xs[i],xs[j]]))==0:
            pair=dict(test='Mann-Whitney U',p=1.,stat=len(xs[i])*len(xs[j])/2,effect='Cliff_delta',estimate=0.,
                      limitation='All values tied. Every label permutation gives the same statistic.')
        else:pair=contrast(xs[i],xs[j],mode,a,b,rng)
        pairs.append(dict(order=[names[i],names[j]],**pair))
    holm(pairs,correction)
    r['pairwise']=pairs
    return r

def signed_probability(d):
    """Two-sided conditional sign flips of nonzero differences, with midranks for ties."""
    ranks=np.rint(2*s.rankdata(np.abs(d))).astype(np.int64)
    n=len(ranks)
    total=n*(n+1)
    plus=int(ranks[d>0].sum())
    low=min(plus,total-plus)
    tied=n-len(set(ranks))
    if n<=64:
        # Integer DP counts subsets at or below the observed smaller rank sum.
        # Its mirror in the upper tail is disjoint except at the centre.
        ways=[1]+[0]*low
        for score in ranks.tolist():
            for k in range(low,score-1,-1):
                ways[k]+=ways[k-score]
        prob=min(1.,(2*sum(ways))/(1<<n))
        method='exact_signed_ranks'
    elif tied==n-1:
        prob=s.binomtest(int((d>0).sum()),n,.5).pvalue
        method='exact_equal_ranks'
    else:
        # Conditional variance of the signed sum includes the tied midranks.
        z=abs(2*plus-total)/float(np.linalg.norm(ranks.astype(float)))
        prob=math.erfc(z/math.sqrt(2))
        method='normal_tie_corrected'
    return low/2,float(prob),dict(method=method,nonzero=n,tied_excess=tied,
                                  zero_method='wilcox',alternative='two-sided',continuity=False)


def paired(x,y,a,b,rng,mode='t'):
    d=np.asarray(x,dtype=float)-np.asarray(y,dtype=float)
    n=len(d)
    need(n>=2 and (np.ptp(d)>0 or (mode=='rank' and d[0]!=0)),'need variable differences or explicitly requested paired ranks with nonzero differences')
    if mode=='auto':
        need(n>=3,'paired_auto requires at least three complete pairs')
        risk=n<30 and (s.shapiro(d)[1]<a or abs(s.skew(d,bias=False))>2)
        mode='rank' if risk else 't'
    need(mode in ('t','rank'),'paired test must be t, rank or auto')
    origin=float(d[0])
    dd=d-origin
    if mode=='rank':
        nz=d[d!=0]
        need(len(nz)>=1,'all paired differences are zero')
        wstat,wp,method=signed_probability(nz)
        pos=int((nz>0).sum());neg=int((nz<0).sum())
        m=pos+neg
        sign=s.binomtest(pos,m,0.5,alternative='two-sided').pvalue
        result=dict(test='Wilcoxon signed-rank',stat=float(wstat),p=float(wp),df=None,
                    difference=describe(d,a),effect='HL_shift',
                    estimate=hl_shift(d) if n<=500 else None,ci=None,
                    zeros_dropped=int(n-len(nz)),signed_rank=method,
                    sign_test=dict(positive=pos,negative=neg,proportion=pos/m,p=float(sign),n=m,
                                   zeros_dropped=int(n-len(nz)),exact_ci=sign_ci(pos,m,a)),
                    limitation='Signed ranks assume independent pairs and symmetric differences under the null. Rank and sign tests omit zeros. The HL shift uses all pairs. Check measurement precision.')
        if method['method']=='exact_equal_ranks':
            result['limitation']='All nonzero absolute differences tied. Exact sign-flip probability assumes independent pairs and symmetric differences under the null. Verify precision and design.'
        if n<=80:
            result['bootstrap']=boot([d],hl_shift,rng,b,a)
        return result
    t,p=s.ttest_1samp(dd,-origin)
    # The paired null is zero, even when computation uses a nonzero origin.
    def dz(v):return (v.mean()+origin)/v.std(ddof=1) if np.ptp(v)>0 else np.nan
    return dict(test='paired t',stat=float(t),p=float(p),df=n-1,difference=describe(d,a),
                effect='paired mean_diff',estimate=float(dd.mean()+origin),
                ci=[float(k)+origin for k in ci(dd.mean(),s.sem(dd),n-1,a)],
                dz=float(dz(dd)),dz_bootstrap=boot([dd],dz,rng,b,a))

def rank_test(x,y,mode,rng,draws):
    """Two-sided |rho| for random pairings conditional on observed marginal ranks."""
    n=len(x)
    need(mode in ('auto','exact','monte_carlo','asymptotic'),'unknown spearman_p')
    if mode=='auto':
        mode='exact' if n<=9 else 'monte_carlo' if n<=500 else 'asymptotic'
    if mode=='asymptotic': return None
    need(mode!='exact' or n<=9,'exact permutation limited to n <= 9')
    # Twice the centered average rank is integer even when the variable has ties.
    # The denominator of rho stays fixed during every permutation.
    def scores(x):return (2*s.rankdata(x)-n-1).astype(np.int64)
    u,v=scores(x),scores(y)
    observed=abs(int(u @ v))
    seed=None
    extreme=0
    if mode=='exact':
        draws=math.factorial(n)
        permutations=itertools.permutations(v.tolist())
        while True:
            batch=list(itertools.islice(permutations,4096))
            if not batch: break
            extreme+=int(np.count_nonzero(np.abs(np.asarray(batch,dtype=np.int64) @ u)>=observed))
        p=extreme/draws
    else:
        need(type(draws) is int and 999<=draws<=1000000,'permutations must be 999..1000000')
        need(n*draws<=100000000,'simulation exceeds work limit. Reduce permutations or review large-sample assumptions.')
        seed=int(rng.integers(0,2**32))
        sampler=np.random.default_rng(seed)
        for _ in range(draws):
            extreme+=int(abs(int(u @ sampler.permutation(v)))>=observed)
        p=(extreme+1)/(draws+1)
    return dict(method=mode,draws=draws,extreme=extreme,p=p,
                statistic='absolute Spearman rho',alternative='two-sided',
                seed=seed,tied_x=n-len(set(x)),tied_y=n-len(set(y)),
                rule='extreme / n!' if mode=='exact' else '(extreme + 1) / (draws + 1)',
                assumption='Exchangeable pairings under independence. Not for clusters or serial dependence.')

def association(x,y,a,b,rng,method,spearman_p='auto',permutations=9999):
    n=len(x)
    need(n>=4 and np.ptp(x)>0 and np.ptp(y)>0,'need >=4 complete pairs with variation')
    need(method in ['pearson','spearman'],'unknown correlation method')
    if method=='pearson':
        xs=np.asarray(x,dtype=float)-x[0];ys=np.asarray(y,dtype=float)-y[0]
        r,p=s.pearsonr(xs,ys)
        boundary=abs(r)>=1-8*np.finfo(float).eps
        limits=np.tanh(np.arctanh(r)+s.norm.ppf([a/2,1-a/2])/np.sqrt(n-3)) if not boundary else None
        fit=s.linregress(xs,ys)
        residual=ys-fit.intercept-fit.slope*xs
        result=dict(test='Pearson',n=n,effect='r',estimate=float(r),ci=[float(k) for k in limits] if limits is not None else None,
                    p=None if boundary else float(p),df=n-2,
                    stat=None if boundary else float(r*np.sqrt((n-2)/(1-r*r))),
                    OLS=dict(intercept=float((y[0]-fit.slope*x[0])+fit.intercept),slope=float(fit.slope),
                             slope_ci=None if boundary else [float(k) for k in ci(fit.slope,fit.stderr,n-2,a)],R2=float(r*r),
                             residual_rms=float(np.sqrt(np.mean(residual**2))),largest_abs_residual=float(max(abs(residual)))))
        loo=_loo_assoc(x,y,'pearson',LOO_MAX)
        if loo:result['leave_one_out']=loo
        if boundary:
            result['limitation']='Perfect or numerically indistinguishable linear dependence. Review deterministic transformations. t, p and Fisher limits are not reported.'
        return result
    # Canonicalize intact pairs before sampling indices and permuting ranks.
    ix=np.lexsort((y,x))
    x,y=np.asarray(x)[ix],np.asarray(y)[ix]
    r,p=s.spearmanr(x,y)
    perm=rank_test(x,y,spearman_p,rng,permutations)
    def corr(i):
        if np.ptp(x[i])==0 or np.ptp(y[i])==0:return np.nan
        return np.corrcoef(s.rankdata(x[i]),s.rankdata(y[i]))[0,1]
    result=dict(test='Spearman asymptotic',n=n,effect='rho',stat=float(r),estimate=float(r),p=float(p),
                bootstrap=boot([np.arange(n)],corr,rng,b,a))
    if perm:
        result.update(test='Spearman '+perm['method']+' permutation',p=perm['p'],permutation=perm)
    loo=_loo_assoc(x,y,'spearman',min(LOO_MAX,250))
    if loo:
        loo['p_method']='asymptotic diagnostic only'
        result['leave_one_out']=loo
    if abs(r)>=1-8*np.finfo(float).eps:
        result['limitation']='Perfect rank association. Check deterministic transformations, ties and design.'
        if not perm: result['p']=None
    return result
