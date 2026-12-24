"""Independent normal-equation check on a tiny synthetic design, plus an offline replay."""
import csv,json,sqlite3,tempfile,sys,subprocess
from pathlib import Path
from contextlib import closing
import numpy as np
from scipy import stats
from adjusted import fit
from run import run
from inspect_case import sha,starter
from verify_recompute import verify


def sample(folder):
    data=[(t+g*10,20*g-t+.2*(t%2),'AB'[g]) for g in (0,1) for t in range(6)]
    raw=data+[(5,4,None)]
    with (folder/'rows.csv').open('w',encoding='utf8',newline='') as f:
        csv.writer(f).writerows([['x','y','batch'],*raw])
    with closing(sqlite3.connect(folder/'db.sqlite')) as con:
        con.execute('CREATE TABLE observations(x INTEGER, y REAL, batch TEXT)')
        con.executemany('INSERT INTO observations VALUES (?,?,?)',reversed(raw))
        con.commit()
    main=dict(test='adjusted_ols',x='x',y='y',adjust=['batch'])
    starter(folder/'rows.csv',folder/'scan.json')
    starter(folder/'db.sqlite',folder/'scan-db.json','observations')
    drafts=[json.loads((folder/f).read_text(encoding='utf8')) for f in ['scan.json','scan-db.json']]
    assert all(d['review_required'] and not d['jobs'] and d['inspected_rows']==13 for d in drafts)
    assert drafts[0]['fields']==drafts[1]['fields']
    cfg=dict(case_id='synthetic-adjustment',design='Independent observations. Common batch slope.',
             evidence='Synthetic table for software verification.',duplicates='keep',bootstrap=200,
             source=dict(path='rows.csv'),mirror=dict(path='db.sqlite',table='observations',
                  map=dict(x='x',y='y',batch='batch')),
             fields=dict(x=dict(type='number',unit='s'),y=dict(type='number',unit='mg'),
                         batch=dict(type='category',levels=['A','B'])),
             jobs=[main,dict(test='pearson',x='x',y='y')])
    def execute(name,plan):
        path=folder/(name+'.json')
        path.write_text(json.dumps(plan),encoding='utf8')
        return run(path,folder/name)
    report=execute('first',cfg)
    assert report['status']=='computed' and report['comparison']['match'],report['alerts']
    a,b=report['jobs']
    assert a['missing']==[13] and a['n_used']==12 and b['n_used']==13
    m=a['result']
    assert m['df']==9 and m['family_size']==2 and m['sign_reversal']
    x,y,cat=zip(*data)
    X=np.column_stack([np.ones(12),x,[g=='B' for g in cat]])
    y=np.asarray(y)
    w=np.linalg.inv(X.T @ X)
    betas=w @ X.T @ y
    residuals=y-X @ betas
    h=np.diag(X @ w @ X.T)
    cov=w @ X.T @ np.diag((residuals/(1-h))**2) @ X @ w
    se=cov[1,1]**.5
    assert np.allclose([m['estimate'],m['se']],[betas[1],se],rtol=1e-9,atol=1e-13)
    assert np.isclose(m['estimate'],-34.4/35) and m['crude_slope']>1.68
    assert np.allclose(m['ci'],stats.t.interval(.95,9,loc=betas[1],scale=se))
    assert np.isclose(m['p'],2*stats.t.sf(abs(betas[1]/se),9),rtol=1e-8,atol=1e-22)
    with (folder/'first'/m['diagnostics_file']).open(encoding='utf8') as f:rows=list(csv.DictReader(f))
    assert len(rows)==12
    for i,row in enumerate(rows):
        use=np.arange(12)!=i
        alt=np.linalg.lstsq(X[use],y[use],rcond=None)[0]
        assert int(row['record'])==i+1 and np.isclose(float(row['slope_without_row']),alt[1])
    assert '方向相反' in (folder/'first/report.md').read_text(encoding='utf8')
    subprocess.run([sys.executable,'-B',str(folder/'first/run.py'),str(folder/'first/replay.json'),
                    str(folder/'second')],check=True)
    assert json.loads((folder/'second/analysis.json').read_text(encoding='utf8'))['jobs'][0]['result']==m
    assert report['before_cleaning']==dict(missing=1,duplicate=0,mismatch=0,outlier=0)
    checked=verify(folder/'first.json',folder/'first')
    assert checked['separate_formula_checks']==['Adjusted OLS (HC3)','Pearson']
    f=folder/'first/analysis.json'
    tamper=json.loads(f.read_text(encoding='utf8'))
    tamper['jobs'][0]['result']['estimate']+=.25
    f.write_text(json.dumps(tamper),encoding='utf8')
    manifest=folder/'first/manifest.json'
    hashes=json.loads(manifest.read_text(encoding='utf8'))
    hashes['analysis.json']=sha(f)
    manifest.write_text(json.dumps(hashes),encoding='utf8')
    try:verify(folder/'first.json',folder/'first')
    except ValueError as exc:assert 'recomputed analysis' in str(exc)
    else:raise AssertionError('Accepted tampered analysis with updated digest')
    print('PASS original-source verification and rehashed result tamper detection')
    denied=execute('misuse',dict(cfg,jobs=[dict(main,test='pearson'),dict(main,adjust=['x']),dict(main,cluster='batch')]))
    assert all('error' in r and 'result' not in r for r in denied['jobs'])
    for column in (np.array(x),np.eye(12)[0],np.zeros(12)):
        try:fit(np.array(x),y,[column],.05)
        except ValueError:pass
        else:raise AssertionError('Unsupported or ill-conditioned model')
    print('PASS 12 paired delete-one refits, HC3, slope reversal, CSV/SQLite, missingness, six negatives, replay')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:sample(Path(d))
