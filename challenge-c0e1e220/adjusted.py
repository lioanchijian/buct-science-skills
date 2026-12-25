"""A prespecified slope controlling for numeric and categorical covariates.

Independent observational units only. The focal slope is the single tested
coefficient. Model diagnostics and the unadjusted comparison use the same rows.
"""
import csv
import numpy as np
from scipy.stats import t
from inference import need,describe,ci


def centered(v):
    w=v-v[0]
    return w-w.mean()


def design(rows,fields,adjust):
    columns=[]
    terms=[]
    for key in adjust:
        definition=fields[key]
        if definition['type']=='number':
            need(definition.get('unit') not in (None,'','?','unknown'),'missing covariate unit '+key)
            values=np.asarray([r[key] for r in rows],float)
            columns.append(centered(values))
            terms.append(dict(field=key,unit=definition['unit'],kind='numeric'))
        else:
            levels=definition.get('levels')
            need(definition['type']=='category' and isinstance(levels,list) and len(levels)>=2 and
                 len(levels)==len(set(levels)) and set(r[key] for r in rows)==set(levels),
                 'declare all and only represented category levels, reference first: '+key)
            for level in levels[1:]:
                columns.append(centered(np.asarray([r[key]==level for r in rows],float)))
                terms.append(dict(field=key,kind='indicator',level=level,reference=levels[0]))
    return columns,terms


def fit(x,y,covariates,alpha):
    """Centered QR for HC3. Residualize x and y separately as a second calculation."""
    xc,yc=centered(x),centered(y)
    n=len(x)
    raw=np.column_stack([xc,*covariates])
    scale=np.linalg.norm(raw,axis=0)
    need(np.all(scale>0) and np.all(np.isfinite(scale)),'constant or nonfinite predictor')
    matrix=np.column_stack([np.ones(n)/np.sqrt(n),raw/scale])
    df=n-matrix.shape[1]
    need(df>=2,'too few residual degrees of freedom')
    condition=np.linalg.cond(matrix)
    need(np.isfinite(condition) and condition<1e8,'rank deficient or ill-conditioned design')
    Q,R=np.linalg.qr(matrix,mode='reduced')
    pinv=np.linalg.solve(R,Q.T)
    beta=pinv @ yc
    slope=float(beta[1]/scale[0])
    resid=yc-matrix @ beta
    h=np.sum(Q*Q,axis=1)
    need(max(h)<1-1e-10,'unit leverage prevents HC3 uncertainty estimation')
    rss=resid @ resid
    need(rss>1e-24*(yc @ yc),'zero residual variance or numerically perfect fit')
    weight=pinv[1]/scale[0]
    se=np.linalg.norm(weight*resid/(1-h))
    need(np.isfinite(se) and se>0,'unidentified HC3 uncertainty')
    z=matrix[:,[0]+list(range(2,matrix.shape[1]))]
    residualized=np.column_stack((xc,yc))
    residualized-=z @ np.linalg.lstsq(z,residualized,rcond=None)[0]
    rx,ry=residualized.T
    independent=(rx @ ry)/(rx @ rx)
    need(np.isclose(independent,slope,rtol=1e-7,atol=1e-10),'residualized slope disagrees')
    stat=slope/se
    crude=(xc @ yc)/(xc @ xc)
    deleted=slope-weight*resid/(1-h)
    r2=1-rss/(yc @ yc)
    out=dict(test='Adjusted OLS (HC3)',effect='adjusted_slope',estimate=slope,se=se,
             ci=ci(slope,se,df,alpha),p=2*t.sf(abs(stat),df),stat=stat,df=df,n=n,
             crude_slope=crude,sign_reversal=bool(crude*slope<0),partial_slope=independent,
             R2=r2,adjusted_R2=1-(1-r2)*(n-1)/df,condition_number=condition,
             focal_VIF=(xc @ xc)/(rx @ rx),max_leverage=max(h),
             deleted_slope_range=[min(deleted),max(deleted)],
             sign_changes_on_deletion=int(np.sum(deleted*slope<0)),
             residual_std_error=np.sqrt(rss/df))
    return out,dict(x_residual=rx,y_residual=ry,model_residual=resid,leverage=h,slope_without_row=deleted)


def plot(path,x,y,check,fit_result,xunit,yunit):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axs=plt.subplots(1,2,figsize=(10,4.4),constrained_layout=True)
    try:
        for ax,xx,yy,title,coef in [
                (axs[0],x,y,'Same rows, unadjusted',fit_result['crude_slope']),
                (axs[1],check['x_residual'],check['y_residual'],'After removing covariates',fit_result['estimate'])]:
            ax.scatter(xx,yy,s=18,c='#086D7A',alpha=.62,lw=0)
            line=np.array([min(xx),max(xx)])
            ax.plot(line,np.mean(yy)+coef*(line-np.mean(xx)),c='#AE4412',linewidth=1.8)
            ax.set_title(title+'\n'+f'slope = {coef:.5g}   n = {len(xx)}',fontsize=11)
            prefix='Residual ' if ax is axs[1] else ''
            ax.set(xlabel=prefix+xunit,ylabel=prefix+yunit)
            ax.grid(alpha=.14)
        fig.savefig(path,dpi=170)
    finally:
        plt.close(fig)
    return matplotlib.__version__


def adjusted_job(rows,j,cfg,alpha,out,index,locked,r,crosscheck):
    x,y=j['x'],j['y']
    adj=j.get('adjust')
    need(isinstance(adj,list) and adj and all(isinstance(k,str) and k for k in adj),
         'name prespecified adjustment fields in adjust')
    keys=[x,y,*adj]
    fields=cfg['fields']
    need(len(set(keys))==len(keys) and set(keys)<=set(fields),'duplicate or unknown predictor')
    need(not any(k in j for k in ('group','pair','order','weights','cluster','interaction','strata')),
         'independent additive model only')
    need(all(fields[k]['type']=='number' and fields[k].get('unit') not in ('',None,'?','unknown')
             for k in [x,y]),'numeric exposure and response with units required')
    selected=[v for v in rows if all(v[k] is not None for k in keys)]
    used=[v['_record'] for v in selected]
    ids=set(used)
    missing=[v['_record'] for v in rows if v['_record'] not in ids]
    r.update(order=['Complete cases'],outside=[],unpaired=[],missing=missing,n_used=len(used),used=[used],
             loss_by_field={k:sum(v[k] is None for v in rows) for k in keys},
             unit=y+' ['+fields[y]['unit']+']',x_unit=x+' ['+fields[x]['unit']+']')
    need(selected,'no complete observations')
    xx,yy=(np.asarray([v[k] for v in selected],float) for k in (x,y))
    r.update(descriptive=[describe(yy,alpha)],x_summary=describe(xx,alpha))
    r['sql_check']=crosscheck([selected],y,r['descriptive'])
    need(not locked,'resolve dictionary, source or unit conflicts before modeling')
    need(len(missing)<=len(rows)*cfg.get('max_loss',.4),'complete-case loss above plan limit')
    from inference import check_units
    check_units([selected],j,cfg,r)
    controls,terms=design(selected,fields,adj)
    z,check=fit(xx,yy,controls,alpha)
    z['controls']=terms
    z['largest_slope_change_record']=used[int(np.argmax(abs(check['slope_without_row']-z['estimate'])))]
    z['diagnostics_file']=f'leverage_{index:02d}.csv'
    with (out/z['diagnostics_file']).open('w',encoding='utf8',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['record',*check])
        writer.writerows(zip(used,*check.values()))
    r['result']=z
    try:r['matplotlib']=plot(out/f'plot_{index:02d}.png',xx,yy,check,z,r['x_unit'],r['unit'])
    except Exception as e:r['plot_error']=str(e)
