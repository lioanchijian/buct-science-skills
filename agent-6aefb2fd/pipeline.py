"""File-based stages with integrity checks, independent SQL reconciliation and safe replay."""
import csv, json, sqlite3, uuid, platform
from collections import Counter
from pathlib import Path
from statistics import mean, median, stdev
from math import isclose, fsum
from contextlib import closing, ExitStack
from source import read, save, sha, prepare, by_group, reconcile, SourceWatch
from draw import render, stats
from svg_review import review
from lookup import align, content_id
import charts
import strata
from source import write_source_data,plot_fields
import matplotlib, PIL, numpy


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def write_table(file, rows):
    with file.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)


def ingest(src, home, c, out, snapshots=None):
    snapshots={} if snapshots is None else snapshots
    data,info=snapshots.pop('data',None) or read(src,c)
    info['snapshot_sha256']=content_id(data)
    save(out / "snapshot.json", data)
    save(out / "profile.json", info)
    expected = c.get("expected_rows")
    if expected is not None and len(data) != expected:
        raise ValueError("unexpected input size, check release and import settings")
    if c.get("mirror"):
        compare=reconcile(data,c,home,snapshots.pop('mirror',None))
        save(out/"comparison.json",compare)
        if not compare["match"]:
            raise ValueError("mirror differs, see comparison.json in incomplete directory")
    if c.get('lookup'):
        rule=c['lookup']
        right,meta=snapshots.pop('lookup',None) or read(Path(home)/rule['path'],rule)
        joined,links=align(data,right,rule)
        meta['snapshot_sha256']=content_id(right)
        save(out/'lookup_rows.json',right)
        save(out/'lookup_profile.json',meta)
        save(out/'aligned.json',joined)
        save(out/'alignment.json',links)


def clean(raw, c, out):
    rows = load(raw / ("aligned.json" if c.get("lookup") else "snapshot.json"))
    p, log = prepare(rows, c)
    save(out / "decisions.json", log)
    save(out / "included.json", p)
    write_table(out / "clean.csv", p)
    # Use all finite raw readings as a transparent diagnostic comparator only.
    raw_y=[]
    for row in rows:
        try:
            value=float(str(row[c['y']]).replace("−","-"))
            if numpy.isfinite(value): raw_y.append(value)
        except (TypeError, ValueError):
            continue
    save(out/"sensitivity.json",dict(
        baseline="All parseable finite responses, including numeric sentinels and repeats. Diagnostic only.",
        raw_n=len(raw_y),raw_mean=mean(raw_y) if raw_y else None,
        analysis_n=len(p),analysis_mean=mean(r["y"] for r in p),
        difference=mean(r["y"] for r in p)-mean(raw_y) if raw_y else None,
        omitted=[r["index"] for r in log if r["action"]=="exclude"]))
    save(
        out / "flow.json",
        dict(
            n_in=len(rows),
            n_out=len(p),
            n_excluded=len(rows) - len(p),
            overlapping_issues=dict(Counter(reason for row in log for reason in row["issues"])),
        ),
    )


def compute(cleaned, c, out):
    series = load(cleaned / "included.json")
    data = []
    for name, g in by_group(series, c):
        row = dict(group=name, **stats(g))
        ys = [p["y"] for p in g]
        row["min"], row["max"] = min(ys), max(ys)
        if c.get("x"):
            xs = [p["x"] for p in g]
            sx, sy = mean(xs), mean(ys)
            xx = fsum((x - sx) ** 2 for x in xs)
            yy = fsum((y - sy) ** 2 for y in ys)
            xy = fsum((x - sx) * (y - sy) for x, y in zip(xs, ys))
            row["pearson_r"] = xy / (xx * yy) ** 0.5 if xx > 0 and yy > 0 else None
            row["ols_slope"] = xy / xx if xx > 0 else None
            row["ols_intercept"] = sy - row["ols_slope"] * sx if xx > 0 else None
        data.append(row)
    # Cross-check the written CSV using SQLite, independent of grouping and Python mean.
    with closing(sqlite3.connect(":memory:")) as db, (cleaned / "clean.csv").open(
        encoding="utf8", newline=""
    ) as f:
        db.execute("create table audit (i integer primary key,g text not null,v real not null)")
        db.executemany(
            "insert into audit values (?,?,?)",
            [(int(r["index"]), r["group"], float(r["y"])) for r in csv.DictReader(f)],
        )
        query = "select g,count(*),avg(v),min(v),max(v) from audit group by g order by g"
        rows = {k: [n, m, lo, hi] for k, n, m, lo, hi in db.execute(query)}
        # Two-pass variance avoids cancellation when readings share a large offset.
        vquery = ("select a.g,avg((a.v-b.m)*(a.v-b.m)) from audit a join "
                  "(select g,avg(v) m from audit group by g) b on a.g=b.g group by a.g order by a.g")
        variances = {k: v for k, v in db.execute(vquery)}
    for row in data:
        n, m, lo, hi = rows[row["group"]]
        if n != row["n"] or not isclose(m, row["mean"], rel_tol=1e-10, abs_tol=1e-12):
            raise ValueError("SQL count/mean mismatch")
        if lo != row["min"] or hi != row["max"]:
            raise ValueError("SQL range mismatch")
        if row["sd"] is not None:
            sd_sql = (max(0.0, variances[row["group"]]) * n / (n - 1)) ** 0.5
            if not isclose(sd_sql, row["sd"], rel_tol=1e-8, abs_tol=1e-9):
                raise ValueError("SQL variance mismatch")
    if len(data) != len(rows):
        raise ValueError("SQL group mismatch")
    save(out / "sql_review.json", dict(query=query, variance_query=vquery,
                                       groups=rows, variance_check="passed"))
    save(out / "summary.json", data)
    save(out / "strata.json",strata.describe(load(cleaned/'decisions.json'),series,bool(c.get('x'))))
    write_table(out / "summary.csv", data)


def chart(cleaned, analysis, c, out):
    decisions=load(cleaned/'decisions.json')
    raw_rows=[d['raw'] for d in decisions]
    write_source_data(out/'source_data.csv',raw_rows,[d['index'] for d in decisions if d['action']=='keep'],
                      plot_fields(c,list(raw_rows[0])))
    marks = render(load(cleaned / "included.json"), c, out, load(cleaned.parent/"01_input/profile.json"))
    if c.get("kind") in charts.SIMPLE:
        charts.review_svg(out/"figure.svg",load(out/"marks.json"))
    else:
        review(out/"figure.svg",load(out/"marks.json"),c)
    summary=load(analysis / "summary.json")
    if len(marks)!=len(summary): raise ValueError("summary/figure group count")
    for item, row in zip(marks, summary):
        if item["group"] != row["group"] or any(row[k] != v for k, v in item["summary"].items()):
            raise ValueError("summary/figure mismatch")


def fmt(v):
    return "NA" if v is None else format(v, ".8g")


def report_data(raw, cleaned, analysis, fig, c):
    info = load(raw / "profile.json")
    flow = load(cleaned / "flow.json")
    summaries = load(analysis / "summary.json")
    stratified=load(analysis/'strata.json')
    marks = load(fig / "marks.json")
    sensitivity=load(cleaned/"sensitivity.json")
    compare=load(raw/"comparison.json") if (raw/"comparison.json").exists() else None
    alignment=load(raw/"alignment.json") if c.get("lookup") else None
    used = [i for g in marks["series"] for i in g["source_indices"]]
    want = [r["index"] for r in load(cleaned / "decisions.json") if r["action"] == "keep"]
    if sorted(used) != want or sum(g["n"] for g in summaries) != flow["n_out"]:
        raise ValueError("population mismatch")
    text = [
        "# " + c.get("title", "Group analysis"),
        "",
        f"Source {info['source']} · SHA256 {info['sha256']}",
        f"Input {info['n']} · eligible {len(want)} · excluded {flow['n_excluded']} · exact repeats {info['exact_repeats']}",
        (f"Paired source check passed for {compare['mirror']['n']} rows including multiplicity."
         if compare else "Single source. No counterpart was configured."),
        f"Diagnostic mean over {sensitivity['raw_n']} parseable responses including flagged values = {fmt(sensitivity['raw_mean'])}. "
        f"Mean after selection = {fmt(sensitivity['analysis_mean'])}. Change = {fmt(sensitivity['difference'])} in response units.",
        "Rule reference: " + c.get("rule_ref", "see config.json"),
        "Overlapping issue counts: " + json.dumps(flow["overlapping_issues"], ensure_ascii=False),
        "",
        c["ylabel"] + " — sample SD uses n−1. NA denotes undefined.",
        "",
    ]
    if alignment is not None:
        text += [f"Lookup {alignment['cardinality']} · {alignment['left_rows']} input rows · "
                 f"{alignment['joined_rows']} joined · {len(alignment['unmatched_left'])} unmatched · "
                 f"{len(alignment['unused_right'])} unused dictionary rows.",""]
    for row in summaries:
        text.append(
            "- "
            + str(row["group"])
            + " — "
            + ", ".join(k + "=" + fmt(v) for k, v in row.items() if k != "group")
        )
    text+=strata.explain(stratified,fmt)
    if c.get("x"):
        text+=["", "Predictor "+c["xlabel"]+". Slopes use response units per predictor unit."]
    if len(summaries)>1 and 'welch' not in c:
        first,second=summaries[:2]
        text+=["",f"Observed mean difference ({first['group']} minus {second['group']}) = "
               f"{fmt(first['mean']-second['mean'])} in response units."]
    if c.get("kind", "scatter" if c.get("x") else "interval") in ("bar", "box", "hist"):
        role = {"bar": "grouped bars", "box": ("box plots with observations" if c.get("points",True) else "box plots without the individual observation overlay"), "hist": "histograms"}
        text += ["", "Figure type: " + role[c["kind"]] + "; summary statistics match the table above."]
    text += [
        "",
        "![Measured data](../04_plot/figure.png)",
        "",
        (fig / "caption.txt").read_text(encoding="utf8"),
    ]
    evidence = dict(
            input=info,
            sensitivity=sensitivity, comparison=compare,alignment=alignment,strata=stratified,
            print_review=marks['print_review'],overplot=marks.get('overplot'),
            flow=flow,
            summary=summaries,
            indices=want,
            metric=c["ylabel"],
            files=["03_analysis/summary.csv", "04_plot/figure.pdf", "02_clean/decisions.json",
                   "03_analysis/strata.json","04_plot/source_data.csv"],
            validation=dict(passed=True, checks=["source_snapshot", "population_lineage",
                                                 "sql_count_mean_range_variance", "figure_summary",
                                                 "group_count"]),
        )
    from reporting import report as compose,unit_review
    if 'welch' in c:
        evidence['unit_review']=unit_review(c,load(cleaned/'decisions.json'),summaries)
        evidence['validation']['checks'].append('independent_unit_keys')
        evidence['validation']['passed']=evidence['unit_review']['passed']
    sql = load(analysis / "sql_review.json")
    evidence['sql_check'] = {'passed': sql['variance_check']=='passed'}
    return compose(c, evidence, text, (fig / 'caption.txt').read_text(encoding='utf8'), fmt)


def report(raw, cleaned, analysis, fig, c, out):
    text, evidence = report_data(raw, cleaned, analysis, fig, c)
    (out / "report.md").write_text(text, encoding="utf8")
    save(out / "evidence.json", evidence)


def run(src, cfg, root):
    with ExitStack() as stack:
        watch=SourceWatch(stack,retain=not (root/"01_input").exists())
        return _run(src,cfg,root,watch)


def _run(src,cfg,root,watch):
    cfg_hash = sha(cfg)
    c = json.loads(cfg.read_text(encoding="utf-8-sig"))
    signature = root / "run.json"
    if signature.exists() and load(signature).get("config") != cfg_hash:
        raise ValueError("configuration changed: use a new output root")
    modules=("pipeline.py","draw.py","source.py","svg_review.py","charts.py","lookup.py","verify.py",
             "printproof.py","heatcheck.py","strata.py","publication.py","reporting.py")
    code = {k: sha(Path(__file__).with_name(k)) for k in modules}
    mirror=cfg.parent/c["mirror"]["path"] if c.get("mirror") else None
    lookup=cfg.parent/c["lookup"]["path"] if c.get("lookup") else None
    identity = dict(
        data=watch.register("data",src,c),
        name=src.name,
        config=cfg_hash,
        config_content=content_id(c),
        code=code,
        python=platform.python_version(),
        matplotlib=matplotlib.__version__,
        pillow=PIL.__version__,
        sqlite=sqlite3.sqlite_version, numpy=numpy.__version__,
        mirror=watch.register("mirror",mirror,c["mirror"]) if mirror else None,
        lookup=watch.register("lookup",lookup,c["lookup"]) if lookup else None,
    )
    if "welch" in c:
        import scipy
        identity["scipy"] = scipy.__version__
    root.mkdir(parents=True, exist_ok=True)
    if signature.exists() and load(signature) != identity:
        raise ValueError("input, rule, environment or code changed: use a new output root")
    if not signature.exists():
        if any(root.iterdir()):
            raise ValueError("choose empty directory")
        save(signature, identity)
        save(root / "config.json", c)
    if load(root / "config.json") != c:
        raise ValueError("configuration snapshot changed")
    raw, cl, an, fig, rep = [
        root / n for n in ["01_input", "02_clean", "03_analysis", "04_plot", "05_report"]
    ]
    stages = [
        (raw, ingest, [src,cfg.parent]),
        (cl, clean, [raw]),
        (an, compute, [cl]),
        (fig, chart, [cl, an]),
        (rep, report, [raw, cl, an, fig]),
    ]
    events = []

    def hashes(path):
        return {p.name: sha(p) for p in sorted(path.iterdir()) if p.name != "checkpoint.json"}

    def unchanged():
        if (cfg_hash != sha(cfg) or not watch.check() or
                any(sha(Path(__file__).with_name(k))!=v for k,v in code.items())):
            raise ValueError("input changed during execution; use a new output root")

    for dest, fn, args in stages:
        tmp = root / ("." + dest.name + "-" + uuid.uuid4().hex)
        try:
            deps={a.name:sha(a/"checkpoint.json") for a in args if a in (raw,cl,an,fig)}
            if dest.exists():
                if load(dest / "checkpoint.json") != {"dependencies":deps,"files":hashes(dest)}:
                    raise ValueError("checkpoint drift, use clean root")
                action = "verified-reuse"
            else:
                tmp.mkdir()
                if dest==raw:fn(*args,c,tmp,snapshots=watch.snapshots)
                else:fn(*args,c,tmp)
                if dest == raw:
                    if (load(tmp/"profile.json")["sha256"] != identity["data"] or
                        (lookup and load(tmp/"lookup_profile.json")["sha256"] != identity["lookup"]) or
                        (mirror and load(tmp/"comparison.json")["mirror"]["sha256"] != identity["mirror"])):
                        raise ValueError("input changed during ingestion")
                unchanged()
                save(tmp / "checkpoint.json", {"dependencies":deps,"files":hashes(tmp)})
                tmp.rename(dest)
                action = "computed"
            if dest == rep and action == "verified-reuse":
                unchanged()
            events.append(dict(stage=dest.name, state=action))
        except Exception as exc:
            events.append(
                dict(stage=dest.name, state="failed", error=str(exc), incomplete_dir=tmp.name)
            )
            save(root / "state.json", events)
            raise
        save(root / "state.json", events)
    from verify import verify
    try:
        verify(root,src,cfg)
        unchanged()
    except Exception as exc:
        save(root/"state.json",events+[dict(stage="verification",state="failed",error=str(exc))])
        raise
    print(", ".join(e["stage"] + " " + e["state"] for e in events))


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Build and verify a reproducible analysis with five recoverable stages.")
    parser.add_argument("source",type=Path,help="CSV, TSV or SQLite snapshot")
    parser.add_argument("config",type=Path,help="JSON analysis specification")
    parser.add_argument("output",type=Path,help="new run directory or matching checkpoints")
    args=parser.parse_args()
    run(args.source,args.config,args.output)
