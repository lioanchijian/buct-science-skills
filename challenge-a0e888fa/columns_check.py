"""Reusable paired-column test with CSV and a native, offline SQLite snapshot. No real study data."""
import csv, json, sqlite3, tempfile
from pathlib import Path
from contextlib import closing
from decimal import Decimal
from table import process, digest
from verify import verify


def load(path):
    with path.open(encoding="utf8",newline="") as f:return list(csv.DictReader(f))


def exercise(d):
    # Reverse insertion, zero, missing spread, special codes and an invalid negative spread.
    records=[
        ('0001','A',20,'1','C'),('0002','A',20,'2','C'),('0003','B',20,'0','C'),
        ('0004','C',20,None,'C'),('0005','D',20,'-1','C'),('0006','E',15,'9.99E2','C'),
        ('0007','F',293.15,'.1','K'),('0008','F',20,'0.10','C'),
        ('0009','G',20,'','C'),('0010','H',15,'ND','C'),
        ('0011','I',None,'0.1','C'),('0012','J',20,'0.05','C')]
    raw=d/'source.csv'
    with raw.open('w',encoding='utf8',newline='') as f:
        w=csv.writer(f)
        w.writerow(['id','key','temp','spread','u'])
        w.writerows(records)
    db=d/'source #1.sqlite'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('CREATE TABLE "Run A" (id TEXT PRIMARY KEY, key TEXT, temp, spread TEXT, u TEXT)')
        conn.executemany('INSERT INTO "Run A" VALUES (?,?,?,?,?)',reversed(records))
        conn.execute('CREATE VIEW v AS SELECT * FROM "Run A"')
        conn.execute('CREATE TABLE mixed(id INTEGER PRIMARY KEY, key, temp, spread, u)')
        conn.executemany('INSERT INTO mixed VALUES(?,?,?,?,?)',[(1,1,15,'1','C'),(2,'1',20,'2','C')])
        conn.commit()
    original=digest(db)
    spec=dict(value='temp',metric='T',unit_column='u',half_column='spread',
              half_kind='SD',half_ref='Synthetic table. SD has the same source unit as T.')
    metric=dict(target='K',units={'K':['1','0'],'C':['1','273.15']},plusminus='center',
                codes={'999':'sentinel','ND':'missing'},numeric_codes=True)
    cfg=dict(layout=dict(table='Run A',id='id',keys=['key'],measurements=[spec]),metrics={'T':metric})
    def run(src,name):
        rule=d/(name+'.json')
        rule.write_text(json.dumps(cfg),encoding='utf8')
        process(src,rule,d/name)
    run(raw,'csv')
    cfg['layout']['format']='sqlite'
    run(db,'db')
    verify(d/'db')
    assert digest(db)==original==digest(d/'db/source.snapshot')
    assert (d/'csv/records.csv').read_bytes()==(d/'db/records.csv').read_bytes()
    assert (d/'csv/audit/ledger.csv').read_bytes()==(d/'db/audit/ledger.csv').read_bytes()
    link=[json.loads(line) for line in (d/'db/lineage.jsonl').read_text(encoding='utf8').splitlines()]
    assert link[0]['sqlite']['order_by']=={'id':'0001'} and link[0]['row_id']=='0001'
    assert link[3]['half_null'] and not link[8]['half_null'] and link[3]['sqlite']['storage']['spread']=='null'
    assert link[8]['sqlite']['storage']['spread']=='text' and link[6]['sqlite']['storage']['temp']=='real'
    ledger=load(d/'db/audit/ledger.csv')
    assert [r['action'] for r in ledger]==['conflict','conflict','keep','hold','hold','hold','keep','duplicate','hold','hold','hold','keep']
    assert ledger[4]['qc']=='invalid_half' and ledger[5]['qc']=='missing_half'
    clean=load(d/'db/audit/clean.csv')
    assert all(row['half_kind']=='SD' and row['clean']=='293.15' for row in clean)
    assert [Decimal(row['uncertainty_half']) for row in clean]==[0,Decimal('.1'),Decimal('.05')]
    base=dict(cfg['layout'])
    for label,update in [('ties',{'order_by':['key']}),('mixed',{'table':'mixed'}),('view',{'table':'v'}),
                         ('typo',{'measurements':[dict(spec,uncertainty_column='spread')]}),
                         ('mixed-order',{'table':'mixed','order_by':['key'],'keys':['id']}),
                         ('missing',{'order_by':['ghost']}),('collision',{'measurements':[dict(spec,half_column='id')]})]:
        cfg['layout']=dict(base,**update)
        try:run(db,'negative-'+label)
        except ValueError:pass
        else:raise AssertionError('Accepted '+label)
    cfg['layout']=base
    # A simulated sidecar on the disposable fixture must stop the static reader before it opens the database.
    Path(str(db)+'-wal').write_bytes(b'pending')
    try:run(db,'negative-wal')
    except ValueError as exc:assert 'journal' in str(exc)
    else:raise AssertionError('Accepted a database with pending writes')
    print('PASS paired columns, deduplication, affine scaling, NULL and empty text, SQL order and eight negatives')


def paired_sentinels(d):
    # Same observations expressed in one cell and in two columns.
    cfg=dict(layout=dict(table="S",keys=["k"],measurements=[
        dict(value="text",metric="inline",unit="C"),
        dict(value="temp",metric="split",unit="C",half_column="sd",half_kind="SD",half_ref="Fixture S")
    ]),metrics={k:dict(target="K",units={"C":[1,"273.15"]},plusminus="center",
                      codes={"999":"sentinel","NA":"missing","-999":"sentinel"},numeric_codes=True)
               for k in ("inline","split")})
    spec=d/"pair.json"
    spec.write_text(json.dumps(cfg),encoding="utf8")
    source=d/"pair.csv"
    with source.open("w",encoding="utf8",newline="") as f:
        w=csv.writer(f)
        w.writerow(["k","temp","sd","text"])
        for k,sd in enumerate(["999","9.99E2","NA","-9.99E2","0","0.05"]):
            w.writerow([k,"20",sd,"20 ± "+sd])
    batch=d/"paired"
    process(source,spec,batch)
    ledger=load(batch/"audit/ledger.csv")
    for k in range(6):
        pair=ledger[2*k:2*k+2]
        assert len(pair)==2
        expected=("hold","missing_half","","") if k<4 else ("keep","ok","293.15",("0","0.05")[k-4])
        assert all(tuple(row[s] for s in ("action","qc","clean","uncertainty_half"))==expected for row in pair)
    qpath=batch/"audit/quality.json"
    q=json.loads(qpath.read_text(encoding="utf8"))
    assert (q["uncertainty_missing"],q["uncertainty_kept"])==(8,4)
    q["by_metric"]["inline"]["uncertainty_kept"]+=1
    qpath.write_text(json.dumps(q),encoding="utf8")
    try:verify(batch/"audit")
    except ValueError as e:assert "uncertainty counts" in str(e)
    else:raise AssertionError("changed uncertainty count accepted")
    print("PASS inline/split sentinel parity, true zero, affine units, tampered count rejected")


def stable_source(d):
    from table import inspect_table
    raw=d/'readings.csv'
    spec=d/'plan.json'
    cfg=dict(layout=dict(table='Example',id='sid',keys=['k'],measurements=[
        dict(value='v',metric='pressure',unit='Pa',half_column='sd',half_kind='SD',half_ref='Appendix A')]),
        metrics=dict(pressure=dict(target='Pa',units={'Pa':[1,0]},plusminus='center',
            numeric_codes=True,codes={'-999':'sentinel'},missing_labels=['sentinel'],
            repair=dict(ref='Appendix A, numbers only',zero_width=True,width=True,group=',',
                        powers=True,footnotes=['†']))))
    spec.write_text(json.dumps(cfg),encoding='utf8')
    data=[['B','0\u200b1','1,000','0'],['A','0\u200b1','1\u200b000','０'],
          ['C','02','2','-9.99 × 10²'],['D','03','3','-999†'],['E','04','4','−９９９']]
    for reverse in (False,True):
        with raw.open('w',encoding='utf8',newline='') as f:
            w=csv.writer(f)
            w.writerow(['sid','k','v','sd'])
            w.writerows(data[::-1] if reverse else data)
        if not reverse:
            draft=d/'draft.json'
            view=inspect_table(raw,draft)
            assert view['inspection']['columns'][2]['first_affected_records']==[2]
            try:process(raw,draft,d/'unreviewed')
            except ValueError as e:assert 'Review field' in str(e)
            else:raise AssertionError('draft accepted')
        run=d/('reverse' if reverse else 'forward')
        process(raw,spec,run)
        rows=load(run/'audit/ledger.csv')
        assert [r['source_id'] for r in rows if r['action']=='keep']==['A']
        winner=next(r for r in rows if r['source_id']=='A')
        assert json.loads(winner['key'])==['0\u200b1'] and winner['uncertainty_half']=='0'
        assert sum(r['qc']=='missing_half' for r in rows)==3
    print('PASS order-stable source, review gate, invisible text preserved in keys, repaired SD codes')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as root:
        exercise(Path(root))
        paired_sentinels(Path(root))
        stable_source(Path(root))
