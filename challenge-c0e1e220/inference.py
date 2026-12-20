"""Independent groups, paired means, bivariate association. Two-sided."""
import itertools, math
import numpy as np
from scipy import stats as s
from scipy.special import gammaln

def need(condition,why):
    if not condition: raise ValueError(why)

def holm(rows):
    good=sorted([r for r in rows if r.get("p") is not None and math.isfinite(r['p'])],key=lambda r:r['p'])
    p=0.
    for i,r in enumerate(good):
        p=max(p,min(1.,r['p']*(len(rows)-i)))
        r.update(holm=p,family_size=len(rows))

def ci(est,se,df,alpha):
    d=s.t.ppf(1-alpha/2,df)*se
    return [est-d,est+d]

def describe(v,a):
    n=len(v)
    if n==0:return dict(n=0)
    lo,q1,med,q3,hi=np.percentile(v,[0,25,50,75,100])
    sd=np.std(v,ddof=1) if n>1 else None
    r=dict(n=n,mean=np.mean(v),sd=sd,min=lo,q1=q1,median=med,q3=q3,max=hi,iqr=q3-q1,
           mean_t_ci=ci(np.mean(v),sd/np.sqrt(n),n-1,a) if n>1 and sd>0 else None,
           skew=s.skew(v,bias=False) if hi>lo and n>2 else None,
           excess_kurtosis=s.kurtosis(v,bias=False) if hi>lo and n>3 else None)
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
    delta=np.mean(x)-np.mean(y)
    vx,vy=x.var(ddof=1)/m,y.var(ddof=1)/n
    if mode=='rank':
        u,p=s.mannwhitneyu(x,y,alternative='two-sided',method='auto')
        return dict(test='Mann-Whitney U',stat=u,p=p,effect='Cliff_delta',estimate=cliff(x,y),
                    bootstrap=boot([x,y],cliff,rng,b,a),mean_diff=delta)
    if mode=='pooled':
        df=m+n-2
        se=np.sqrt(((m-1)*m*vx+(n-1)*n*vy)/df*(1/m+1/n))
    else:
        df=(vx+vy)**2/(vx**2/(m-1)+vy**2/(n-1))
        se=np.sqrt(vx+vy)
    t=delta/se
    return dict(test=mode+' t',stat=t,df=df,p=2*s.t.sf(abs(t),df),effect='mean_diff',
                estimate=delta,ci=ci(delta,se,df,a),se=se,hedges_g=g(x,y),
                g_bootstrap=boot([x,y],g,rng,b,a))

def groups(xs,names,mode,a,b,rng):
    k=len(xs)
    n=np.array(list(map(len,xs)))
    need(k>=2 and min(n)>=2,"need >=2 groups with >=2 units each")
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
    holm(pairs)
    r['pairwise']=pairs
    return r

def paired(x,y,a,b,rng):
    d=x-y
    n=len(d)
    need(n>=2 and np.ptp(d)>0,'need >=2 nonconstant paired differences')
    t,p=s.ttest_rel(x,y)
    def dz(v):return v.mean()/v.std(ddof=1) if np.ptp(v)>0 else np.nan
    return dict(test='paired t',stat=t,p=p,df=n-1,difference=describe(d,a),
                effect='paired mean_diff',estimate=d.mean(),ci=ci(d.mean(),s.sem(d),n-1,a),
                dz=dz(d),dz_bootstrap=boot([d],dz,rng,b,a))

def association(x,y,a,b,rng,method):
    n=len(x)
    need(n>=4 and np.ptp(x)>0 and np.ptp(y)>0,'need >=4 complete pairs with variation')
    need(method in ['pearson','spearman'],'unknown correlation method')
    if method=='pearson':
        r,p=s.pearsonr(x,y)
        boundary=abs(r)>=1-8*np.finfo(float).eps
        limits=np.tanh(np.arctanh(r)+s.norm.ppf([a/2,1-a/2])/np.sqrt(n-3)) if not boundary else None
        fit=s.linregress(x,y)
        residual=y-fit.intercept-fit.slope*x
        result=dict(test='Pearson',n=n,effect='r',estimate=r,ci=limits,p=None if boundary else p,df=n-2,
                    stat=None if boundary else r*np.sqrt((n-2)/(1-r*r)),
                    OLS=dict(intercept=fit.intercept,slope=fit.slope,
                             slope_ci=None if boundary else ci(fit.slope,fit.stderr,n-2,a),R2=r*r,
                             residual_rms=np.sqrt(np.mean(residual**2)),largest_abs_residual=max(abs(residual))))
        if boundary:
            result['limitation']='Perfect or numerically indistinguishable linear dependence. Review deterministic transformations. t, p and Fisher limits are not reported.'
        return result
    r,p=s.spearmanr(x,y)
    def corr(i):
        if np.ptp(x[i])==0 or np.ptp(y[i])==0:return np.nan
        return np.corrcoef(s.rankdata(x[i]),s.rankdata(y[i]))[0,1]
    result=dict(test='Spearman asymptotic',n=n,effect='rho',stat=r,estimate=r,p=p,
                bootstrap=boot([np.arange(n)],corr,rng,b,a))
    if abs(r)>=1-8*np.finfo(float).eps:
        result.update(p=None,limitation='Perfect rank association. Asymptotic p withheld. Check ties and design.')
    return result
