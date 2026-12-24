"""Local integration tests. No network or participant data needed."""
import json, sqlite3, tempfile, csv, math, sys
from pathlib import Path
import numpy as np
from scipy import stats
from run import run
from inference import groups, paired, association, cliff, holm
from inspect_case import sha
from proportions import fisher


def binary_cases():
    z=fisher([[1,9],[4,6]],['A','B'],.05)
    # Enumerate all tables with 5 events in two groups of size 10.
    tail=sum(math.comb(10,i)*math.comb(10,5-i) for i in (0,1,4,5))
    assert abs(z['p']-tail/math.comb(20,5))<1e-12 and abs(z['estimate']+.3)<1e-14
    assert np.allclose(z['ci'],[-.5988321919985742,.08242332347106351],atol=1e-12,rtol=0)
    zero=fisher([[3,0],[0,3]],['A','B'],.05)
    assert zero['stat'] is None and zero['odds_ratio_state'].startswith('infinite') and abs(zero['p']-.1)<1e-12
    with tempfile.TemporaryDirectory() as folder:
        d=Path(folder)
        plan=dict(case_id='binary',source=dict(path='items.csv'),key=['id'],duplicates='drop_exact',
                  evidence='Synthetic inspection outcomes',design='One row per independent item',
                  fields={'id':dict(type='text'),'lot':dict(type='category',levels=['A','B','C']),
                          'pass':dict(type='category',levels=['yes','no'])},
                  jobs=[dict(test='fisher',group='lot',order=['A','B'],y='pass',event='yes')])
        data=[(str(i),'A' if i<10 else 'B','yes' if i in (0,10,11,12,13) else 'no') for i in range(20)]
        with (d/'items.csv').open('w',encoding='utf8',newline='') as fh:
            w=csv.writer(fh)
            w.writerow(['id','lot','pass'])
            w.writerows(data+[data[2],('20','A',''),('21','C','yes')])
        for policy in ['drop_exact','keep']:
            path=d/'plan.json'
            path.write_text(json.dumps(dict(plan,duplicates=policy)),encoding='utf8')
            r=run(path,d/policy)
            j=r['jobs'][0]
            if policy=='keep':
                assert r['status']=='partial' and 'result' not in j and 'repeated' in j['error']
            else:
                assert r['status']=='computed' and j['n_used']==20 and j['missing']==[22] and j['outside']==[23]
                assert j['sql_check']['table']==[[1,9],[4,6]] and j['result']['adjusted_p']==z['p']
                assert (d/policy/'plot_01.png').is_file()
                assert run(d/policy/'replay.json',d/'again')['jobs']==r['jobs']
    print('PASS integer Fisher tail, Wilson/Newcombe, zero cells, repeated id, SQL, exclusions and replay')

def test():
    root=Path(__file__).resolve().parent
    rng=np.random.default_rng(558)
    with tempfile.TemporaryDirectory() as folder:
        d=Path(folder)
        plan=json.loads((root/'demo.json').read_text(encoding='utf8'))
        plan['source']['path']=str(root/'demo.csv')
        with (root/'demo.csv').open(encoding='utf8') as f:
            reader=csv.DictReader(f)
            rows=list(reader)
        con=sqlite3.connect(d/'lab.sqlite')
        con.execute('CREATE TABLE lab(unit TEXT,batch TEXT, reading REAL, day TEXT)')
        con.executemany("insert into lab values (?,?,?,?)",
                        [(r['unit'],r['batch'],None if r['reading']=='NA' else float(r['reading']),r['day']) for r in reversed(rows)])
        con.commit()
        plan['mirror']={'path':'lab.sqlite','table':'lab','map':{k:k for k in plan['fields']}}
        def trial(target):
            (d/'plan.json').write_text(json.dumps(plan),encoding='utf8')
            return run(d/'plan.json',d/target)
        r=trial('good')
        assert r['status']=='computed',r['alerts']
        assert r['n_raw']==18 and r['n_clean']==17 and r['comparison']['match']
        u,v=r['jobs']
        assert u['n_used']==10 and u['missing']==[7] and u['descriptive'][0]['mean']==4
        z=u['result']
        assert z['stat']==-2 and z['df']==8 and z['se']==1 and z['estimate']==-2
        assert abs(z['p']-.080516237957)<1.e-10 and abs(z['holm']-2*z['p'])<1.e-10
        assert r['correction']=='holm' and z.get('correction','holm')=='holm'
        assert np.allclose(z['ci'],[-4.306004135,.306004135])
        assert v['flags'][2]['records']==[18] and v['sensitivity_n']==[5,5,5]
        assert len(v['result']['pairwise'])==3
        assert all(sha(d/'good'/k)==h for k,h in json.loads((d/'good'/'manifest.json').read_text()).items())
        assert (d/'good'/'plot_01.png').read_bytes()[:4]==b'\x89PNG'
        assert 'Holm' in (d/'good'/'report.md').read_text(encoding='utf8')
        rr=run(d/'good'/'replay.json',d/'replay')
        assert rr['jobs']==r['jobs']
        print('PASS nominal, dictionary, SQLite row multiset, exclusions, IQR, Holm, interval, PNG, manifest, replay')
        con.execute('UPDATE lab SET reading = 100 WHERE unit = "01"')
        con.commit()
        con.close()
        plan['jobs']=plan['jobs'][:1]
        bad=trial('changed')
        assert bad['status']=='partial' and bad['comparison']['only_source']['n']==1 and 'result' not in bad['jobs'][0]
        plan['mirror']['table']='absent'
        assert trial('missing_table')['status']=='failed'
        del plan['mirror']
        plan['fields']['reading']['unit']='?'
        assert trial('unknown_unit')['status']=='partial'
        plan['fields']['reading']['unit']='mg/L'
        plan['max_loss']=.01
        assert 'loss' in trial('missing')['jobs'][0]['error']
        plan['key']=['day']
        assert trial('conflict')['key_review']
        print('PASS mirror conflict, missing table, unknown unit, high loss, duplicate key conflict')
        print('Demo-only untreated A reading mean with duplicated unit =',np.mean([float(i['reading']) for i in rows if i['batch']=='A' and i['reading']!='NA']))
    x=np.array([3.,5.,8.,10.,13.,25.])
    y=np.array([7.,8.,5.,8.,9.,12.])
    q=np.array([1.,9.,7.,3.,1.,4.])
    a,b=.05,200
    for mode in ['welch','pooled']:
        result=groups([x,y],['x','y'],mode,a,b,rng)
        t,p=stats.ttest_ind(x,y,equal_var=(mode=='pooled'))
        assert np.allclose([result['stat'],result['p']],[t,p])
        result=groups([x,y,q],['x','y','q'],mode,a,b,rng)
        if mode=='pooled': assert np.allclose([result['stat'],result['p']],stats.f_oneway(x,y,q))
        else:
            w=1/np.array([stats.sem(t)**2 for t in (x,y,q)])
            m=np.array([i.mean() for i in (x,y,q)])
            between=sum(w[i]*w[j]*(m[i]-m[j])**2 for i,j in [(0,1),(1,2),(0,2)])/sum(w)
            den=sum((1-v/sum(w))**2/5 for v in w)
            assert np.isclose(result['stat'],between/2/(1+den/4))
    assert np.isclose(cliff(x,y),np.mean(np.sign(x[:,None]-y)))
    assert np.isclose(paired(x,y,a,b,rng)['stat'],stats.ttest_1samp(x-y,0)[0])
    assert np.isclose(association(x,y,a,b,rng,'pearson')['estimate'],np.corrcoef(x,y)[0,1])
    assert np.isclose(association(x,y,a,b,rng,'spearman')['estimate'],np.corrcoef(stats.rankdata(x),stats.rankdata(y))[0,1])
    for method in ['pearson','spearman']:
        perfect=association(x,2*x-1,a,b,rng,method)
        assert perfect['limitation']
        if method=='pearson':assert perfect['p'] is None
        else:assert perfect['permutation']['method']=='exact' and 0<perfect['p']<1
    sx=np.arange(1.,6.)
    sy=np.array([1.,2.,3.,5.,4.])
    exact=association(sx,sy,a,b,rng,'spearman')
    assert exact['p']==10/120 and exact['permutation']['extreme']==10
    tied=association(np.array([1.,1.,2.,3.,5.]),np.array([5.,4.,4.,2.,1.]),a,b,rng,'spearman')
    assert tied['p']==1/15 and tied['permutation']['tied_x']==tied['permutation']['tied_y']==1
    assert association(sx,sy,a,b,rng,'spearman','asymptotic')['p']<.05<exact['p']
    monte=association(sx,sy,a,b,np.random.default_rng(32),'spearman','monte_carlo',1999)['permutation']
    assert monte['p']==(monte['extreme']+1)/2000
    assert monte==association(sx,sy,a,b,np.random.default_rng(32),'spearman','monte_carlo',1999)['permutation']
    print('PASS exact rank pairings, average ranks, finite randomization and reproducible replay')
    for arg in [np.array([5.]),np.ones(5)]:
        try:groups([x,arg],['x','y'],'welch',a,b,rng)
        except ValueError:continue
        raise AssertionError('insufficient or constant group accepted')
    h=[{'p':p} for p in (.04,.03,.001)]
    holm(h)
    assert np.allclose([v['holm'] for v in h],[.06,.06,.003])
    h=[{'p':p} for p in (.04,.03,.001)]
    holm(h,'bonferroni')
    assert np.allclose([v['adjusted_p'] for v in h],[.12,.09,.003]) and all('holm' not in v for v in h)
    h=[{'p':p} for p in (.04,.03,.001)]
    holm(h,'bh')
    assert np.allclose([v['adjusted_p'] for v in h],[.04,.04,.003]) and h[0]['correction']=='bh'
    assert all('holm' not in v for v in h)
    for corr in ('bh','bonferroni','holm'):
        pair=groups([x,y,x+3],['x','y','z'],'rank',a,200,rng,corr)['pairwise']
        assert all(row['correction']==corr and 'adjusted_p' in row for row in pair)
    try: holm(h,'sidak')
    except ValueError: pass
    else: raise AssertionError('unknown correction accepted')
    # paired rank route, sign test and exact interval
    pr=paired(x,y,a,b,rng,'rank')
    w=stats.wilcoxon(x-y,zero_method='wilcox')
    assert np.isclose(pr['stat'],w.statistic) and np.isclose(pr['p'],w.pvalue)
    st=pr['sign_test']
    assert st['positive']+st['negative']+pr['zeros_dropped']==len(x) and st['exact_ci'][0]<=st['proportion']<=st['exact_ci'][1]
    auto=paired(x,y,a,b,rng,'auto')
    assert auto['test'] in ('paired t','Wilcoxon signed-rank')
    zx=np.array([1.,2.,3.,4.,5.,6.]); zy=np.ones(6)
    zr=paired(zx,zy,a,b,rng,'rank')
    assert zr['zeros_dropped']==1 and zr['sign_test']['n']==5 and np.isclose(zr['p'],0.0625) and np.isclose(zr['sign_test']['p'],0.0625)
    wz=np.array([1.,2.,3.,4.,5.]); wy=np.array([1.,1.,3.,4.,5.])
    zr=paired(wz,wy,a,b,rng,'rank')
    assert zr['zeros_dropped']==4 and zr['sign_test']['n']==1 and zr['sign_test']['positive']==1
    assert np.isclose(zr['sign_test']['p'],1.0) and zr['sign_test']['exact_ci'][0]<=0.5<=zr['sign_test']['exact_ci'][1]
    # a large shared offset must not change the mean difference or its test
    base=groups([x,y],['x','y'],'welch',a,b,rng)
    shifted=groups([x+1e9,y+1e9],['x','y'],'welch',a,b,rng)
    assert np.isclose(shifted['estimate'],base['estimate'],rtol=1e-9,atol=1e-6)
    assert np.isclose(shifted['p'],base['p'],rtol=1e-6) and base['leave_one_out']['n_dropped']==12
    pl=paired(x+1e9,y+1e9,a,b,rng)
    assert np.isclose(pl['estimate'],base['estimate'],rtol=1e-9,atol=1e-6)
    lo=association(x,y,a,b,rng,'pearson')
    assert lo['leave_one_out']['n_dropped']==6 and len(lo['leave_one_out']['estimate_range'])==2
    print('PASS Welch / pooled t and F, paired t and rank, Cliff, correlations, shift invariance, leave-one-out, Holm')
def precision_checks():
    from inference import describe
    from verify_recompute import verify,check_model
    from run import crosscheck
    x=np.array([0.,0.,.125,.375,1.,.125,.25])
    p,q=(describe(x+shift,.05) for shift in [0,1e15])
    for k in ('sd','iqr','skew','excess_kurtosis'):
        assert np.isclose(p[k],q[k]),k
    assert np.isclose(p['shapiro']['W'],q['shapiro']['W'])
    assert crosscheck([[dict(y=y,_record=i) for i,y in enumerate(x+1e15)]],'y',[q])['passed']
    d=np.array([5.,3.,4.,2.,1.])
    def paired_test(v):return paired(v,np.zeros_like(v),.05,500,np.random.default_rng(10))
    a=paired_test(d)
    b=paired_test(d[::-1])
    assert np.isclose(a['dz'],3/np.sqrt(2.5)) and np.isclose(a['dz'],b['dz'])
    assert np.isclose(paired_test(-d)['dz'],-a['dz'])
    assert np.allclose(a['dz_bootstrap']['ci'],b['dz_bootstrap']['ci'])
    resampled=np.random.default_rng(10).choice(np.sort(d),size=(500,5),replace=True)
    kept=resampled[resampled.std(axis=1)>0]
    ref=kept.mean(axis=1)/kept.std(axis=1,ddof=1)
    assert np.allclose(a['dz_bootstrap']['ci'],np.quantile(ref,[.025,.975]))
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        p=root/'paired.json'
        q=root/'audit'
        with (root/'measure.csv').open('w',encoding='utf8',newline='') as f:
            w=csv.writer(f)
            w.writerow(['person','visit','y','fixed'])
            for i in range(5):w.writerow([i,'B',10+i,3])
            for i in reversed(range(5)):w.writerow([i,'A',10+i+d[i],3])
            w.writerow([6,'B',12,3])
        cfg=dict(case_id='paired-test',source=dict(path='measure.csv'),design='Paired visits',
            evidence='Synthetic repeated measures',key=['person','visit'],duplicates='keep',
            fields=dict(person=dict(type='text'),visit=dict(type='category',levels=['A','B']),
                        y=dict(type='number',unit='mg'),fixed=dict(type='number',unit='mg')),
            jobs=[dict(test='paired',pair='person',group='visit',order=['A','B'],y=k) for k in ['y','fixed']],
            bootstrap=200,alpha=.1)
        p.write_text(json.dumps(cfg),encoding='utf8')
        report=run(p,q)
        assert report['status']=='partial',report['alerts']
        ok,blocked=report['jobs']
        assert ok['unpaired']==[11] and ok['result']['n_pairs']==5 and ok['result']['family_size']==2
        assert np.isclose(ok['result']['dz'],a['dz']) and blocked['unavailable']['p'] is None
        assert verify(p,q)['separate_formula_checks']==['paired t']
        with (q/'clean.csv').open(encoding='utf8',newline='') as f:
            rows={int(row['_record']):row for row in csv.DictReader(f)}
        ok['result']['dz']*=-1
        try:check_model(ok,rows,cfg['fields'],.1)
        except ValueError:pass
        else:raise AssertionError('Sign error escaped independent check')
    print('PASS stable spread, paired direction, bootstrap, missing visit, constant difference and independent replay')

if __name__=="__main__":
    test()
    binary_cases()
    precision_checks()
