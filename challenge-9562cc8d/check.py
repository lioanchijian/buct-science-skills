from pathlib import Path
import sqlite3, tempfile, json, csv
from draw import run
from verify import check
from source import save, sha
from printproof import overplot, proof
from charts import _pearson
from xml.etree import ElementTree as ET

base = Path(__file__).parent
source = base / "demo.csv"
with tempfile.TemporaryDirectory() as t:
    home = Path(t)
    c = json.loads((base / "demo.json").read_text(encoding="utf8"))
    for kind in ["scatter", "line", "ecdf", "interval"]:
        c["kind"] = kind
        c["caption_language"] = "both"
        config = home / "config.json"
        save(config, c)
        out = home / kind
        run(source, config, out)
        check(source, out)
        load = lambda f: json.loads((out / f).read_text(encoding="utf8"))
        s = load("marks.json")
        assert s['print_review']['effective_min_pt']>=7
        if kind=='scatter':
            assert overplot([dict(group='A',source_indices=[1,2],x=[1,1],y=[2,2]),
                             dict(group='B',source_indices=[3],x=[1],y=[2])])['coincident_rows']==[[1,2,3]]
            try: proof(out/'figure.svg',dict(c,target_width_mm=70,min_print_pt=7))
            except ValueError as e: assert 'min_print_pt' in str(e)
            else: raise AssertionError('Unreadable reduction accepted')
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
    # documented two-argument verify must find a relative mirror next to plot.json
    (home / "inputs").mkdir()
    (home / "work").mkdir()
    csv2 = home / "inputs" / "data.csv"
    csv2.write_text("id,g,x,y\n1,A,0,1.5\n2,A,1,2.5\n3,B,0,3\n4,B,1,4\n", encoding="utf8")
    db2 = home / "work" / "other.db"
    with sqlite3.connect(db2) as con:
        con.execute("create table obs(id text,g text,x real,y real)")
        con.executemany("insert into obs values(?,?,?,?)",
                        [("1", "A", 0, 1.5), ("2", "A", 1, 2.5), ("3", "B", 0, 3), ("4", "B", 1, 4)])
    con.close()
    cfg2 = home / "work" / "plot2.json"
    save(cfg2, dict(id="id", group="g", x="x", y="y", xlabel="X (s)", ylabel="Y (mV)",
                    kind="scatter", mirror={"path": "other.db", "table": "obs"}))
    out2 = home / "work" / "mirrored"
    run(csv2, cfg2, out2)
    check(csv2, out2)
    with sqlite3.connect(db2) as con:
        con.execute("UPDATE obs SET y=9 WHERE id='1'")
    con.commit()
    con.close()
    try:
        check(csv2, out2)
    except ValueError as exc:
        assert "mirror drift" in str(exc)
    else:
        raise AssertionError("changed mirror escaped two-argument verify")
    print("PASS relative mirror beside config is rechecked by two-argument verify")

    # bar, box, histogram and correlation heatmap share the row lineage and export gates
    demo = json.loads((base / "demo.json").read_text(encoding="utf8"))
    for kind, extra in [("bar", {"stat": "mean", "error": "ci95"}), ("box", {}), ("hist", {"density": True, "bins": 4})]:
        cfg = dict(demo, kind=kind, caption_language="both", size_mm=[150, 95], **extra)
        if kind == "hist":
            cfg.pop("x")
            cfg.pop("xlabel")
        save(config, cfg)
        out = home / ("simple-" + kind)
        run(source, config, out)
        check(source, out, config)
        marks = json.loads((out / "marks.json").read_text(encoding="utf8"))
        assert marks["kind"] == kind and len(marks["series"]) == 2
        if kind == "bar":
            assert marks["series"][0]["value"] == 3 and marks["series"][0]["error_half"] > 0
        if kind == "box":
            assert marks["series"][0]["summary"]["median"] == 3 and marks["series"][0]["fences"][0] <= 1.5
        if kind == "hist":
            assert sum(marks["series"][0]["counts"]) > 0
        marks["series"][0]["source_indices"].append(99)
        save(out / "marks.json", marks)
        m = json.loads((out / "manifest.json").read_text(encoding="utf8"))
        m["files"]["marks.json"] = sha(out / "marks.json")
        save(out / "manifest.json", m)
        try:
            check(source, out, config)
        except ValueError as exc:
            assert "mark identity" in str(exc), str(exc)
        else:
            raise AssertionError("wrong " + kind + " mark identity escaped")
    save(config,dict(demo,kind="bar",stat="median",error="ci95"))
    try:
        run(source,config,home/"invalid-ci")
    except ValueError as exc:
        assert "only to the mean" in str(exc)
    else:
        raise AssertionError("mean t interval on median")
    hm = {k: v for k, v in demo.items() if k not in ("x", "y", "limits", "missing", "xlabel", "ylabel", "order", "group", "id")}
    hm.update(kind="heatmap", caption_language="both", variables=["x", "y"], xlabel="Variable", ylabel="Variable", size_mm=[160, 120])
    save(config, hm)
    out = home / "heatmap"
    run(source, config, out)
    check(source, out, config)
    marks = json.loads((out / "marks.json").read_text(encoding="utf8"))
    assert marks["kind"] == "heatmap" and marks["variables"] == ["x", "y"] and marks["matrix"][0][0] == 1.0
    assert marks["contrast"]["minimum"]>=4.5
    assert _pearson([1e215,2e215,3e215],[1,2,3])==1
    assert _pearson([1e-205,2e-205,3e-205],[1,2,3])==1
    assert _pearson([2,2,2],[1,2,3]) is None
    assert len(marks['omissions'])==1
    for filename in ('figure.svg','figure.png'):
        file=out/filename
        original=file.read_bytes()
        meta=json.loads((out/'manifest.json').read_text(encoding='utf8'))
        if filename.endswith('svg'):
            tree=ET.parse(file)
            next(node for node in tree.iter() if node.get('id')=='heat-0-1').set('opacity','0')
            tree.write(file,encoding='utf-8')
        else:
            file.write_bytes((out/'gray.png').read_bytes())
        meta['files'][filename]=sha(file)
        save(out/'manifest.json',meta)
        try: check(source,out,config)
        except ValueError as exc: assert 'heatmap' in str(exc)
        else: raise AssertionError('Invalid color field accepted')
        file.write_bytes(original)
        meta['files'][filename]=sha(file)
        save(out/'manifest.json',meta)
    with (out/"source_data.csv").open(encoding="utf8",newline="") as f:
        assert next(csv.reader(f))==["source_row","x","y"]
    for field in ("cells","source_pairs","ids","omissions"):
        wrong=dict(marks)
        wrong[field]={} if field=="source_pairs" else []
        save(out/"marks.json",wrong)
        audit=json.loads((out/"manifest.json").read_text(encoding="utf8"))
        audit["files"]["marks.json"]=sha(out/"marks.json")
        save(out/"manifest.json",audit)
        try:
            check(source,out,config)
        except ValueError as exc:
            assert "heatmap" in str(exc)
        else:
            raise AssertionError("unverified heatmap field: "+field)
    marks["matrix"][0][1] += 0.01
    save(out / "marks.json", marks)
    m = json.loads((out / "manifest.json").read_text(encoding="utf8"))
    m["files"]["marks.json"] = sha(out / "marks.json")
    save(out / "manifest.json", m)
    try:
        check(source, out, config)
    except ValueError as exc:
        assert "heatmap r mismatch" in str(exc), str(exc)
    else:
        raise AssertionError("heatmap correlation mutation escaped")
    # delivered evidence: minimal source data and recorded palette audit
    fresh = home / "evidence"
    save(config, demo)
    run(source, config, fresh)
    check(source, fresh, config)
    with (fresh / "source_data.csv").open(encoding="utf8", newline="") as f:
        sd = list(csv.reader(f))
    assert sd[0] == ["source_row", "id", "cohort", "x", "y"] and len(sd) == 9, sd[0]
    marks = json.loads((fresh / "marks.json").read_text(encoding="utf8"))
    pal = marks["palette"]
    assert pal["normal"] >= 40 and pal["deuteranopia"] >= 25 and pal["protanopia"] >= 25 and pal["luminance_range"] >= 10, pal
    sd[1][3] = "999"
    with (fresh / "source_data.csv").open("w", encoding="utf8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(sd)
    m = json.loads((fresh / "manifest.json").read_text(encoding="utf8"))
    m["files"]["source_data.csv"] = sha(fresh / "source_data.csv")
    save(fresh / "manifest.json", m)
    try:
        check(source, fresh, config)
    except ValueError as exc:
        assert "source data export" in str(exc), str(exc)
    else:
        raise AssertionError("altered source data escaped")
    marks["palette"]["protanopia"] = 1.0
    save(fresh / "marks.json", marks)
    m["files"]["marks.json"] = sha(fresh / "marks.json")
    save(fresh / "manifest.json", m)
    try:
        check(source, fresh, config)
    except ValueError as exc:
        assert "palette audit" in str(exc), str(exc)
    else:
        raise AssertionError("understated palette audit escaped")
    print("PASS bar, box, histogram and heatmap with tamper checks; source data and palette audit")

    many=home/'groups.csv'
    names=['Sample '+x for x in 'ABCDEFGH']
    with many.open('w',encoding='utf8',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['id','cohort','x','y'])
        for i,g in enumerate(names):
            for j in (1,2,3):
                writer.writerow([i*3+j,g,j,i*4+j])
    config=home/'eight.json'
    spec=json.loads((base/'demo.json').read_text('utf8'))
    spec.update(order=names,kind='line',size_mm=[200,135],caption_language='both')
    save(config,spec)
    batch=home/'eight'
    run(many,config,batch)
    check(many,batch,config)
    assert '纳入 24 行' in (batch/'caption.txt').read_text('utf8')
    svg=batch/'figure.svg'
    original=svg.read_text('utf8')
    manifest=json.loads((batch/'manifest.json').read_text('utf8'))
    for altered,reason in [
        (original.replace('id="data-series-0"','id="data-series-0" opacity="0"',1),'invisible'),
        (original.replace('Sample A','Temp').replace('Sample B','Sample A').replace('Temp','Sample B'),'legend'),
        (original.replace('style="stroke: #0072b2; stroke-width: 0.65"','style="stroke: #cc8b00; stroke-width: 0.65"',1),'stroke')]:
        assert altered!=original,reason
        svg.write_text(altered,encoding='utf8')
        manifest['files']['figure.svg']=sha(svg)
        save(batch/'manifest.json',manifest)
        try:check(many,batch,config)
        except ValueError as exc:assert reason in str(exc),str(exc)
        else:raise AssertionError('SVG change passed '+reason)
    print('PASS eight series, bilingual caption, hidden group, legend swap, marker paint')
