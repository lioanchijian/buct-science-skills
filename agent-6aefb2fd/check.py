import tempfile, sqlite3, csv
from pathlib import Path
from contextlib import closing
import pipeline as m

base = Path(__file__).parent
src = base / "demo.csv"
cfg = base / "demo.json"


def expect_error(call, detail):
    try:
        call()
    except Exception as e:
        if detail not in str(e):
            raise
    else:
        raise AssertionError("not detected: " + detail)


with tempfile.TemporaryDirectory() as td:
    home = Path(td)
    dest = home / "out"
    old = m.chart

    def fail(*a):
        raise RuntimeError("simulated rendering interruption")

    m.chart = fail
    expect_error(lambda: m.run(src, cfg, dest), "simulated")
    assert not (dest / "04_plot").exists()
    assert m.load(dest / "state.json")[-1]["stage"] == "04_plot"
    m.chart = old
    m.run(src, cfg, dest)
    assert [r["state"] for r in m.load(dest / "state.json")] == ["verified-reuse"] * 3 + [
        "computed"
    ] * 2
    result = m.load(dest / "05_report/evidence.json")
    assert result["indices"] == list(range(1, 9))
    assert [r["mean"] for r in result["summary"]] == [3, 5]
    assert result["summary"][0]["ols_slope"] == 2
    assert result["input"]["exact_repeats"] == 1
    assert result["flow"]["n_excluded"] == 3
    m.run(src, cfg, dest)
    assert all(r["state"] == "verified-reuse" for r in m.load(dest / "state.json"))
    (dest / "03_analysis/summary.csv").write_text("x", encoding="utf8")
    expect_error(lambda: m.run(src, cfg, dest), "checkpoint drift")
    spec = m.load(cfg)
    spec["table"] = "Lab 1"
    config = home / "db.json"
    m.save(config, spec)
    expect_error(lambda: m.run(src, config, dest), "changed")
    db = home / "fixture.db"
    with closing(sqlite3.connect(db)) as con, src.open() as f:
        con.execute('create table "Lab 1"(id text,cohort text,x real,y text)')
        con.executemany('insert into "Lab 1" values(?,?,?,?)', list(csv.reader(f))[1:])
        con.commit()
    m.run(db, config, home / "sql")
    assert result["summary"] == m.load(home / "sql/05_report/evidence.json")["summary"]
    print(
        "PASS interruption recovery, rerun, population, arithmetic, report, drift and SQLite parity"
    )
    with closing(sqlite3.connect(db)) as con:
        con.execute("CREATE TABLE obs(t INTEGER, y REAL, note TEXT)")
        con.executemany("INSERT INTO obs VALUES(?,?,?)",[(1,20,None),(1,20,''),(2,30,'ok')])
        con.commit()
    spec=dict(table="obs",x="t",y="y",xlabel="Time (min)",ylabel="Voltage (mV)",
              kind="scatter",dedup_exact=True)
    m.save(config,spec)
    m.run(db,config,home/"nullable")
    v=m.load(home/"nullable/05_report/evidence.json")
    assert v['indices']==[1,2,3] and v["summary"][0]["mean"]==70/3
    print("PASS SQLite NULL and empty text stay distinct under exact deduplication")
    spec=m.load(cfg)
    spec.update(kind="bar",stat="mean",error="ci95")
    bar_cfg=home/"bar.json"
    m.save(bar_cfg,spec)
    m.run(src,bar_cfg,home/"bar")
    marks=m.load(home/"bar/04_plot/marks.json")
    ev=m.load(home/"bar/05_report/evidence.json")
    assert marks["kind"]=="bar" and [s["value"] for s in marks["series"]]==[3,5]
    assert all(s["error_half"] is not None for s in marks["series"])
    assert ev["validation"]["passed"] and len(ev["summary"])==2
    assert m.load(home/"bar/03_analysis/sql_review.json")["variance_check"]=="passed"
    print("PASS bar chart shares the summary table, SQL range/variance checks and validation block")
    for kind,extra in [("box",{}),("hist",{"density":True,"bins":4})]:
        spec=m.load(cfg); spec.update(kind=kind,**extra)
        if kind=="hist": spec.pop("x"); spec.pop("xlabel")
        kcfg=home/(kind+".json"); m.save(kcfg,spec)
        m.run(src,kcfg,home/kind)
        mk=m.load(home/kind/"04_plot/marks.json")
        ev2=m.load(home/kind/"05_report/evidence.json")
        assert mk["kind"]==kind and len(mk["series"])==2 and ev2["validation"]["passed"]
    print("PASS box and histogram charts share summary, SQL and validation checks")
    from verify import verify as verify_run
    checked=verify_run(home/"bar")
    assert checked["checked"] and checked["kept"]==8 and checked["groups_checked"]==["A","B"]
    import shutil
    bad=home/"badcheck"; shutil.copytree(home/"bar",bad)
    target=bad/"03_analysis/summary.json"
    data=m.load(target); data[0]["mean"]+=0.25; m.save(target,data)
    try: verify_run(bad)
    except ValueError as exc: assert "hash" in str(exc).lower() or "statistic" in str(exc).lower(), str(exc)
    else: raise AssertionError("tampered summary escaped verification")
    print("PASS standalone verifier rechecks checkpoints, SQL statistics, plot lineage and evidence; tampering rejected")

    # The dictionary is in reverse order, and has a third code absent from the study.
    source=home/"patients.csv"
    source.write_text(src.read_text(encoding='utf8').replace('cohort','site').replace(',A,',',01,')
                      .replace(',B,',',02,'),encoding='utf8')
    dictionary=home/'sites.csv'
    original='code,label\n02,B\n01,A\n03,C\n'
    dictionary.write_text(original,encoding='utf8')
    rule=dict(path='sites.csv',on={'site':'code'},take={'label':'cohort'},cardinality='many_to_one')
    settings=m.load(cfg)
    settings['lookup']=rule
    config=home/'lookup.json'
    m.save(config,settings)
    joined=home/'join'
    m.run(source,config,joined)
    assert verify_run(joined,source,config)['originals_checked']
    assert not verify_run(joined)['originals_checked']
    ev=m.load(joined/'05_report/evidence.json')
    links=ev['alignment']
    assert ev['summary']==result['summary'] and links['left_rows']==links['joined_rows']==11
    assert links['unused_right']==[3] and links['right_row_per_left']==[2]*4+[1]*5+[2]*2
    assert 'cohort' not in m.load(joined/'01_input/snapshot.json')[0]
    assert 'cohort' in m.load(joined/'01_input/aligned.json')[0]
    dictionary.write_text(original+'01,B\n',encoding='utf8')
    expect_error(lambda:verify_run(joined,source,config),'lookup input changed')
    expect_error(lambda:m.run(source,config,joined),'changed')
    expect_error(lambda:m.run(source,config,home/'duplicate'),'duplicate lookup key')
    dictionary.write_text(original,encoding='utf8')
    rule['cardinality']='one_to_one'
    m.save(config,settings)
    expect_error(lambda:m.run(source,config,home/'unique'),'duplicate left key')
    rule['cardinality']='many_to_one'
    m.save(config,settings)
    source.write_text(source.read_text(encoding='utf8').replace('001,01,','001,1,'),encoding='utf8')
    expect_error(lambda:m.run(source,config,home/'zero'),'unmatched left keys')
    rule['unmatched']='keep'
    m.save(config,settings)
    kept=home/'missing'
    m.run(source,config,kept)
    assert m.load(kept/'01_input/alignment.json')['unmatched_left']==[1]
    assert m.load(kept/'02_clean/decisions.json')[0]['issues']==['missing group']
    assert verify_run(kept,source,config)['kept']==7
    from lookup import align
    _,audit=align([{'site':1}],[{'code':'1','label':'A'}],rule)
    assert audit['unmatched_left']==[1] and audit['unused_right']==[1]
    expect_error(lambda:align([{'site':'A'}],[{'code':'','label':'a'}],rule),'blank or duplicate')
    expect_error(lambda:align([{'site':'A','cohort':'a'}],[{'code':'A','label':'b'}],rule),'collision')
    print('PASS keyed joins preserve left rows, identifiers and raw data; bad cardinality, drift and missing keys detected')

    raw=home/'cohorts.csv'
    raw.write_text("id,g,t,v\n1,A,1,4\n2,A,2,3\n3,A,3,2\n4,B,6,10\n5,B,7,9\n6,B,8,8\n"
                   "7,B,9,ND\n8,B,,ND\n9,,1,2\n",encoding='utf8')
    config=home/'cohorts.json'
    m.save(config,dict(id='id',group='g',x='t',xlabel='Time (s)',y='v',ylabel='Reading (V)',
                       missing={'y':['ND']},kind='scatter',order=['A','B']))
    out=home/'stratified'
    m.run(raw,config,out)
    assert verify_run(out,raw,config)['kept']==6
    s=m.load(out/'03_analysis/strata.json')
    assert s['unknown_group_rows']==[9] and s['loss_gap_pp']==40
    assert s['groups'][1]['excluded_rows']==[7,8] and s['groups'][1]['missing_response']==2
    assert s['reversal'] and s['pooled_r']>0 and all(g['pearson_r']==-1 for g in s['groups'])
    assert 'opposite sign' in (out/'05_report/report.md').read_text(encoding='utf8')
    print('PASS distinct selection denominators and pooled/within-group reversal')

    from reporting import bind, welch
    tagged=home/'chinese.json'
    doc=home/'report'
    spec=dict(m.load(base/'demo.json'),report_language='zh',caption_language='both',
              report_template='排除 {{flow.n_excluded}} 行。A 组平均 {{groups.A.mean}}，差值 {{welch.difference}}。',
              welch=dict(order=['A','B'],independent_units='Synthetic example, one independent observation per retained ID.'))
    m.save(tagged,spec)
    m.run(base/'demo.csv',tagged,doc)
    assert verify_run(doc,base/'demo.csv',tagged)['kept']==8
    evidence=m.load(doc/'05_report/evidence.json')
    assert evidence['bound_fields']=={'flow.n_excluded':3,'groups.A.mean':3,'welch.difference':-2}
    assert evidence['welch']['lower'] < -2 < evidence['welch']['upper']
    assert '排除 3 行。A 组平均 3，差值 -2。' in (doc/'05_report/report.md').read_text('utf8')
    assert '| A | 6 | 4 | 2 | 33.33% |' in (doc/'05_report/report.md').read_text('utf8')
    spec['welch']['order']=['B','A']
    reversed_test=welch(spec,evidence['summary'])
    assert reversed_test['difference']==2 and reversed_test['lower']==-evidence['welch']['upper']
    assert reversed_test['p']==evidence['welch']['p']
    expect_error(lambda:bind('{{groups.A.mu}}',{},m.fmt),'Unknown report field')
    expect_error(lambda:welch({'welch':{'order':['A','B']}},evidence['summary']),'independent_units')
    print('PASS bilingual caption, Chinese report, field references and independent Welch check')
