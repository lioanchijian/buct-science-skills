"""Independent groups, paired means, bivariate association. Two-sided."""
import itertools, math
import numpy as np
from scipy import stats as s
from scipy.special import gammaln

def need(condition,why):
    if not condition: raise ValueError(why)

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
    if m+n>LOO_MAX or m<2 or n<2:return None
    base=float(np.mean(x)-np.mean(y))
    est=[];pv=[]
    for drop,keep in [(x,y),(y,x)]:
        other=x if drop is x else y
        sign=1 if drop is x else -1
        for i in range(len(drop)):
            rest=np.delete(drop,i)
            d=sign*(np.mean(rest)-np.mean(other))
            if mode=='rank':
                p=s.mannwhitneyu(rest,other,alternative='two-sided',method='auto').pvalue
            else:
                p=s.ttest_ind(rest,other,equal_var=(mode=='pooled')).pvalue
            est.append(float(d));pv.append(float(p))
    return dict(estimate_range=_range(est),p_range=_range(pv),
                p_changes_sign=bool(min(pv)<=a<max(pv)),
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

def contrast(x,y,mode,a,b,rng):
    m,n=len(x),len(y)
    # Subtract a shared working origin so large offsets do not erase spread.
    origin=float(x[0])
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
    loo=_loo_contrast(x,y,mode,a)
    if loo:result['leave_one_out']=loo
    return result

def groups(xs,names,mode,a,b,rng,correction='holm'):
    k=len(xs)
    n=np.array(list(map(len,xs)))
    need(k>=2 and min(n)>=2,"need >=2 groups with >=2 units each")
    origin=float(xs[0][0])
    xs=[np.asarray(x,dtype=float)-origin for x in xs]
    var=np.array([x.var(ddof=1) for x in xs])
    need(min(var)>0,"constant group: review, do not infer automatically")
    l,lp=s.levene(*xs,center='median')
    r=dict(levene_median=dict(F=l,df=[k-1,sum(n)-k],p=lp),order=names)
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
        pair=contrast(xs[i],xs[j],mode,a,b,rng)
        pairs.append(dict(order=[names[i],names[j]],**pair))
    holm(pairs,correction)
    r['pairwise']=pairs
    return r

def paired(x,y,a,b,rng,mode='t'):
    d=np.asarray(x,dtype=float)-np.asarray(y,dtype=float)
    n=len(d)
    need(n>=2 and np.ptp(d)>0,'need >=2 nonconstant paired differences')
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
        w=s.wilcoxon(nz,zero_method='wilcox',alternative='two-sided',mode='auto')
        pos=int((nz>0).sum());neg=int((nz<0).sum())
        m=pos+neg
        sign=s.binomtest(pos,m,0.5,alternative='two-sided').pvalue
        result=dict(test='Wilcoxon signed-rank',stat=float(w.statistic),p=float(w.pvalue),df=None,
                    difference=describe(d,a),effect='HL_shift',
                    estimate=hl_shift(d) if n<=500 else None,ci=None,
                    zeros_dropped=int(n-len(nz)),
                    sign_test=dict(positive=pos,negative=neg,proportion=pos/m,p=float(sign),n=m,
                                   zeros_dropped=int(n-len(nz)),exact_ci=sign_ci(pos,m,a)),
                    limitation='Zero differences are dropped from both the rank test and the sign test and reported separately; HL shift and sign test are additive.')
        if n<=80:
            result['bootstrap']=boot([d],hl_shift,rng,b,a)
        return result
    t,p=s.ttest_1samp(dd,-origin)
    # The paired null is zero, even when computation uses a nonzero origin.
    def dz(v):return (v.mean()+origin)/v.std(ddof=1) if np.ptp(v)>0 else np.nan
    return dict(test='paired t',stat=float(t),p=float(p),df=n-1,difference=describe(d,a),
                effect='paired mean_diff',estimate=float(dd.mean()+origin),
                ci=[float(k)+origin for k in ci(dd.mean(),s.sem(dd),n-1,a)],
                dz=float(dz(dd)),dz_bootstrap=boot([np.sort(dd)],dz,rng,b,a))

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
