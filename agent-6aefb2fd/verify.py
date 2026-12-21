"""Read-only independent re-check of a completed five-stage run directory.

Usage: python -B verify.py RUN_DIR
Re-hashes checkpoints, recomputes group statistics through SQLite and compares
the analysis table, plot lineage and report evidence without writing files.
"""
import csv, hashlib, json, sqlite3, sys
from collections import Counter, defaultdict
from contextlib import closing
from math import isclose
from pathlib import Path
from statistics import mean, stdev

STAGES = ["01_input", "02_clean", "03_analysis", "04_plot", "05_report"]
DEPS = {"01_input": [], "02_clean": ["01_input"], "03_analysis": ["02_clean"],
        "04_plot": ["02_clean", "03_analysis"], "05_report": ["01_input", "02_clean", "03_analysis", "04_plot"]}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


def check_checkpoints(root):
    state = load(root / "state.json")
    if [r["stage"] for r in state] != STAGES or any(r["state"] not in ("computed", "verified-reuse") for r in state):
        raise ValueError("incomplete or failed stage history")
    for name in STAGES:
        folder = root / name
        cp = load(folder / "checkpoint.json")
        wanted = {p.name: sha(p) for p in sorted(folder.iterdir()) if p.name != "checkpoint.json"}
        if cp.get("files") != wanted:
            raise ValueError("checkpoint hash mismatch for " + name)
        expected_deps = {d: sha(root / d / "checkpoint.json") for d in DEPS[name]}
        if cp.get("dependencies") != expected_deps:
            raise ValueError("checkpoint dependency mismatch for " + name)
    return state


def check_input(root):
    identity = load(root / "run.json")
    profile = load(root / "01_input/profile.json")
    snapshot = load(root / "01_input/snapshot.json")
    if profile.get("sha256") != identity.get("data") or len(snapshot) != profile.get("n"):
        raise ValueError("input snapshot or hash mismatch")
    config = load(root / "config.json")
    return config, identity, profile


def check_clean(root, profile):
    decisions = load(root / "02_clean/decisions.json")
    included = load(root / "02_clean/included.json")
    flow = load(root / "02_clean/flow.json")
    with (root / "02_clean/clean.csv").open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    keep = [r["index"] for r in decisions if r["action"] == "keep"]
    if [r["index"] for r in included] != keep or [int(r["index"]) for r in rows] != keep:
        raise ValueError("clean projection disagrees with keep decisions")
    if (flow.get("n_in"), flow.get("n_out"), flow.get("n_excluded")) != (
            len(decisions), len(keep), len(decisions) - len(keep)):
        raise ValueError("flow counts mismatch")
    issues = Counter(reason for row in decisions for reason in row["issues"])
    if dict(issues) != flow.get("overlapping_issues"):
        raise ValueError("overlapping issue counts mismatch")
    return rows, keep


def check_analysis(root, rows):
    summary = load(root / "03_analysis/summary.json")
    include = load(root / "02_clean/included.json")
    groups = defaultdict(list)
    for r in include:
        groups[r["group"]].append(r)
    order = [row["group"] for row in summary]
    if set(order) != set(groups) or len(order) != len(set(order)):
        raise ValueError("summary groups differ from cleaned groups")
    with closing(sqlite3.connect(":memory:")) as db, (root / "02_clean/clean.csv").open(encoding="utf8", newline="") as f:
        db.execute("create table audit (i integer primary key, g text not null, v real not null)")
        db.executemany("insert into audit values (?,?,?)",
                       [(r["index"], r["group"], r["y"]) for r in csv.DictReader(f)])
        q = "select g,count(*),avg(v),min(v),max(v) from audit group by g order by g"
        sql = {g: (n, m, lo, hi) for g, n, m, lo, hi in db.execute(q)}
        vq = ("select a.g,avg((a.v-b.m)*(a.v-b.m)) from audit a join "
              "(select g,avg(v) m from audit group by g) b on a.g=b.g group by a.g order by a.g")
        var = {g: v for g, v in db.execute(vq)}
    for row in summary:
        ys = [p["y"] for p in groups[row["group"]]]
        n = len(ys)
        exp_sd = stdev(ys) if n > 1 else None
        checks = [row["n"] == n, row["min"] == min(ys), row["max"] == max(ys),
                  isclose(row["mean"], mean(ys), rel_tol=1e-10, abs_tol=1e-12)]
        if exp_sd is not None:
            checks.append(isclose(row["sd"], exp_sd, rel_tol=1e-10, abs_tol=1e-12))
        sn, sm, slo, shi = sql[row["group"]]
        checks += [sn == n, isclose(sm, row["mean"], rel_tol=1e-9, abs_tol=1e-9),
                   slo == row["min"], shi == row["max"]]
        if n > 1:
            checks.append(isclose((max(0.0, var[row["group"]]) * n / (n - 1)) ** 0.5, row["sd"],
                                  rel_tol=1e-7, abs_tol=1e-8))
        if not all(checks):
            raise ValueError("statistics disagree for group " + str(row["group"]))
    with (root / "03_analysis/summary.csv").open(encoding="utf8", newline="") as f:
        table = list(csv.DictReader(f))
    if [r["group"] for r in table] != order or len(table) != len(summary):
        raise ValueError("summary.csv rows differ")
    for text_row, row in zip(table, summary):
        for k, v in row.items():
            if k == "group":
                continue
            cell = text_row.get(k, "")
            if v is None:
                if cell != "":
                    raise ValueError("summary.csv null mismatch " + k)
            elif not isclose(float(cell), v, rel_tol=1e-12, abs_tol=1e-12):
                raise ValueError("summary.csv value mismatch " + k)
    return summary


def check_plot(root, config, summary, keep):
    marks = load(root / "04_plot/marks.json")
    used = sorted(i for s in marks["series"] for i in s["source_indices"])
    if used != sorted(keep) or len(marks["series"]) != len(summary):
        raise ValueError("figure lineage differs from kept rows")
    for s, row in zip(marks["series"], summary):
        if s["group"] != row["group"] or any(row[k] != v for k, v in s["summary"].items()):
            raise ValueError("figure summary differs for " + str(row["group"]))
    kind = config.get("kind", "scatter" if config.get("x") else "interval")
    if marks.get("kind") != kind:
        raise ValueError("figure kind mismatch")
    if not (root / "04_plot/caption.txt").read_text(encoding="utf8").strip():
        raise ValueError("empty caption")
    if (root / "04_plot/figure.png").read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("bad PNG")
    import charts
    from svg_review import review
    if kind in charts.SIMPLE:
        charts.verify_simple(marks, load(root / "02_clean/included.json"), config)
        charts.review_svg(root / "04_plot/figure.svg", marks)
    else:
        if marks.get("palette")!=charts.check_palette([s["color"] for s in marks["series"]]):
            raise ValueError("palette audit mismatch")
        review(root / "04_plot/figure.svg", marks)


def check_report(root, summary, keep, flow, profile):
    ev = load(root / "05_report/evidence.json")
    if ev.get("summary") != summary or ev.get("indices") != keep or ev.get("flow") != flow:
        raise ValueError("evidence differs from stages")
    if ev.get("input", {}).get("sha256") != profile.get("sha256"):
        raise ValueError("evidence input hash differs")
    if not ev.get("validation", {}).get("passed"):
        raise ValueError("validation block not passed")
    for rel in ev.get("files", []):
        if not (root / rel).is_file():
            raise ValueError("evidence references missing file " + rel)
    text = (root / "05_report/report.md").read_text(encoding="utf8")
    for row in summary:
        if str(row["group"]) not in text:
            raise ValueError("report omits group " + str(row["group"]))
    return ev


def verify(root):
    root = Path(root)
    state = check_checkpoints(root)
    config, identity, profile = check_input(root)
    rows, keep = check_clean(root, profile)
    summary = check_analysis(root, rows)
    check_plot(root, config, summary, keep)
    flow = load(root / "02_clean/flow.json")
    check_report(root, summary, keep, flow, profile)
    return dict(checked=True, stages=len(state), rows=profile.get("n"), kept=len(keep),
                groups=len(summary), groups_checked=[r["group"] for r in summary])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("verify.py RUN_DIR")
    result = verify(sys.argv[1])
    print("PASS verified", result["rows"], "input rows,", result["kept"], "kept,", result["groups"], "groups")
