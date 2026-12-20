from pathlib import Path
import sqlite3, tempfile, json, csv
from draw import run
from verify import check
from source import save, sha
from xml.etree import ElementTree as ET

base = Path(__file__).parent
source = base / "demo.csv"
with tempfile.TemporaryDirectory() as t:
    home = Path(t)
    c = json.loads((base / "demo.json").read_text(encoding="utf8"))
    for kind in ["scatter", "line", "ecdf", "interval"]:
        c["kind"] = kind
        config = home / "config.json"
        save(config, c)
        out = home / kind
        run(source, config, out)
        check(source, out)
        load = lambda f: json.loads((out / f).read_text(encoding="utf8"))
        s = load("marks.json")
        assert [v["summary"]["median"] for v in s["series"]] == [3, 5]
        assert load("manifest.json")["kept"] == 8
        s["series"][0]["x"][0] += 0.1
        save(out / "marks.json", s)
        m = load("manifest.json")
        m["files"]["marks.json"] = sha(out / "marks.json")
        save(out / "manifest.json", m)
        try:
            check(source, out)
        except ValueError as e:
            assert "geometry" in str(e)
        else:
            raise AssertionError("coordinate mutation escaped")
    db = home / "fixture.db"
    with sqlite3.connect(db) as con, source.open() as f:
        con.execute("create table observations(id text,cohort text,x real,y text)")
        con.executemany("insert into observations values(?,?,?,?)", list(csv.reader(f))[1:])
    con.close()
    c.update(table="observations", kind="scatter")
    save(config, c)
    run(db, config, home / "sql")
    check(db, home / "sql")
    print("PASS: all four mutations detected and read-only SQLite verified")
    csvfile=home/"visits.csv"
    csvfile.write_text("time,y\n0,2\n1,5\n2,ND\n3,6\n4,7\n",encoding="utf8")
    save(config,dict(x="time",y="y",kind="line",missing={"y":["ND"]},
                     xlabel="Time (min)",ylabel="Response (mV)"))
    out=home/"broken"
    run(csvfile,config,out)
    check(csvfile,out)
    assert load("marks.json")["series"][0]["break_before"]==[2]
    art=ET.parse(out/"figure.svg")
    path=art.find('.//*[@id="data-series-0"]/{http://www.w3.org/2000/svg}path')
    vertices=path.get("d").split("M")
    assert len(vertices)==3
    path.set("d","M"+vertices[1]+"L"+vertices[2])
    art.write(out/"figure.svg",encoding="utf8")
    meta=load("manifest.json")
    meta["files"]["figure.svg"]=sha(out/"figure.svg")
    save(out/"manifest.json",meta)
    try:
        check(csvfile,out)
    except ValueError as exc:
        assert "gap linkage" in str(exc)
    else: raise AssertionError("reconnected missing visit escaped detection")
    print("PASS missing visit splits the line and an edited SVG cannot reconnect it unnoticed")
