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
    spec.update(kind="bar",stat="median",error="ci95")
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
