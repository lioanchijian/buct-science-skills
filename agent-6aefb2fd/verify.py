"""Read-only independent re-check of a completed five-stage run directory.

Usage: python -B verify.py RUN_DIR
Re-hashes checkpoints, recomputes group statistics through SQLite and compares
the analysis table, plot lineage and report evidence without writing files.
"""
import csv, hashlib, json, sqlite3, sys
from collections import Counter, defaultdict
from contextlib import closing
from math import isclose, isfinite, fsum
from pathlib import Path
from statistics import mean, stdev, median
from lookup import align, content_id
from source import read, prepare, reconcile, signature
from source import check_source_data,plot_fields
from printproof import proof,overplot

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


def check_input(root,src,cfg):
    identity = load(root / "run.json")
    profile = load(root / "01_input/profile.json")
    snapshot = load(root / "01_input/snapshot.json")
    if profile.get("sha256") != identity.get("data") or len(snapshot) != profile.get("n"):
        raise ValueError("input snapshot or hash mismatch")
    config = load(root / "config.json")
    if content_id(config)!=identity.get('config_content'):
        raise ValueError('configuration changed')
    expected_code=('pipeline.py','draw.py','source.py','svg_review.py','charts.py','lookup.py','verify.py',
                   'printproof.py','heatcheck.py','strata.py','publication.py','reporting.py')
    if identity.get('code')!={f:sha(Path(__file__).with_name(f)) for f in expected_code}:
        raise ValueError('implementation changed; verify with the recorded version')
    if (content_id(snapshot)!=profile.get('snapshot_sha256') or
            profile['exact_repeats']!=len(snapshot)-len({signature(r.values()) for r in snapshot}) or
            profile['fields']!=list(snapshot[0])):
        raise ValueError('source snapshot changed')
    if (src is None)!=(cfg is None): raise ValueError('pass both source and original configuration')
    if src is not None:
        src,cfg=Path(src),Path(cfg)
        if sha(cfg)!=identity['config'] or json.loads(cfg.read_text(encoding='utf-8-sig'))!=config:
            raise ValueError('original config changed')
        original,info=read(src,config)
        info['snapshot_sha256']=content_id(original)
        if info!=profile or info['snapshot_sha256']!=content_id(snapshot):
            raise ValueError('source differs from snapshot')
    if config.get('mirror'):
        comparison=load(root/'01_input/comparison.json')
        if not comparison['match'] or comparison['mirror']['sha256']!=identity['mirror']:
            raise ValueError('mirror comparison mismatch')
        if src is not None and comparison!=reconcile(snapshot,config,cfg.parent):
            raise ValueError('original mirror changed')
    if config.get('lookup'):
        folder=root/'01_input'
        right=load(folder/'lookup_rows.json')
        meta=load(folder/'lookup_profile.json')
        rule=config['lookup']
        if meta['sha256']!=identity['lookup'] or meta['snapshot_sha256']!=content_id(right):
            raise ValueError('lookup snapshot changed')
        if src is not None:
            orig,record=read(cfg.parent/rule['path'],rule)
            record['snapshot_sha256']=content_id(orig)
            if record!=meta: raise ValueError('lookup input changed')
        snapshot,links=align(snapshot,right,rule)
        if links!=load(folder/'alignment.json') or content_id(snapshot)!=content_id(load(folder/'aligned.json')):
            raise ValueError('lookup lineage drift')
    return config,identity,profile,snapshot


def independent_selection(snapshot,config):
    from decimal import Decimal,InvalidOperation
    groups={}
    prior=set()
    for i,record in enumerate(snapshot,1):
        def text(key,default):
            x=record.get(config[key]) if config.get(key) else default
            return str(x) if x is not None else ''
        signature=tuple((k,type(v).__name__,repr(v)) for k,v in sorted(record.items()))
        repeated=signature in prior
        prior.add(signature)
        group=text('group','All')
        ident=text('id',str(i))
        codes=config.get('missing',{})
        if group.strip() in codes.get('group',[]) or ident.strip() in codes.get('id',[]):continue
        if not group.strip() or not ident.strip() or (repeated and config.get('dedup_exact')):continue
        row=dict(index=i,id=ident,group=group)
        for k in (['x','y'] if config.get('x') else ['y']):
            raw=text(k,'').strip()
            if not raw or raw in config.get('missing',{}).get(k,[]):break
            try:value=Decimal(raw.replace('−','-'))
            except InvalidOperation:break
            if not value.is_finite() or not isfinite(float(value)):break
            low,high=config.get('limits',{}).get(k,[None,None])
            if (low is not None and value<Decimal(str(low))) or (high is not None and value>Decimal(str(high))):break
            row[k]=float(value)
        else:groups[i]=row
    return groups


def check_clean(root, profile, snapshot, config):
    decisions = load(root / "02_clean/decisions.json")
    included = load(root / "02_clean/included.json")
    flow = load(root / "02_clean/flow.json")
    with (root / "02_clean/clean.csv").open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    keep = [r["index"] for r in decisions if r["action"] == "keep"]
    oracle=independent_selection(snapshot,config)
    if list(oracle)!=keep or list(oracle.values())!=included:
        raise ValueError('Independent selection disagrees with row identity or measurement')
    projected,log=prepare(snapshot,config)
    if content_id(log)!=content_id(decisions) or content_id(projected)!=content_id(included):
        raise ValueError('decisions or included data differ from original rows and mapping')
    expected_csv=[{k:'' if v is None else str(v) for k,v in point.items()} for point in projected]
    if rows!=expected_csv: raise ValueError('clean CSV values differ from included points')
    raw=[]
    for row in snapshot:
        try: value=float(str(row[config['y']]).replace('−','-'))
        except (TypeError,ValueError): continue
        if isfinite(value):raw.append(value)
    sensitivity=load(root/'02_clean/sensitivity.json')
    avg=mean(r['y'] for r in projected)
    check=dict(raw_n=len(raw),raw_mean=mean(raw) if raw else None,analysis_n=len(projected),
               analysis_mean=avg,difference=avg-mean(raw) if raw else None,
               omitted=[r['index'] for r in log if r['action']=='exclude'])
    if any(sensitivity.get(k)!=v for k,v in check.items()):
        raise ValueError('sensitivity comparator differs from source')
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
    from strata import describe as stratify
    decisions=load(root/'02_clean/decisions.json')
    expected=stratify(decisions,include,bool(load(root/'config.json').get('x')))
    if content_id(expected)!=content_id(load(root/'03_analysis/strata.json')):
        raise ValueError('stratified exclusions, denominators or associations differ')
    groups = defaultdict(list)
    for r in include:
        groups[r["group"]].append(r)
    order = [row["group"] for row in summary]
    if set(order) != set(groups) or len(order) != len(set(order)):
        raise ValueError("summary groups differ from cleaned groups")
    with closing(sqlite3.connect(":memory:")) as db, (root / "02_clean/clean.csv").open(encoding="utf8", newline="") as f:
        db.execute("create table audit (i integer primary key, g text not null, v real not null)")
        db.executemany("insert into audit values (?,?,?)",
                       [(int(r["index"]), r["group"], float(r["y"])) for r in csv.DictReader(f)])
        q = "select g,count(*),avg(v),min(v),max(v) from audit group by g order by g"
        sql = {g: (n, m, lo, hi) for g, n, m, lo, hi in db.execute(q)}
        vq = ("select a.g,avg((a.v-b.m)*(a.v-b.m)) from audit a join "
              "(select g,avg(v) m from audit group by g) b on a.g=b.g group by a.g order by a.g")
        var = {g: v for g, v in db.execute(vq)}
    evidence=load(root/'03_analysis/sql_review.json')
    if (evidence.get('groups')!={k:list(v) for k,v in sql.items()} or
            evidence.get('variance_check')!='passed' or evidence.get('query')!=q or evidence.get('variance_query')!=vq):
        raise ValueError('SQL evidence mismatch')
    for row in summary:
        ys = [p["y"] for p in groups[row["group"]]]
        n = len(ys)
        exp_sd = stdev(ys) if n > 1 else None
        ordered=sorted(ys)
        def percentile(q):
            h=(n-1)*q
            a=int(h)
            return ordered[a]+(h-a)*(ordered[min(n-1,a+1)]-ordered[a])
        for field,number in [('median',median(ys)),('q1',percentile(.25)),('q3',percentile(.75))]:
            if not isclose(row[field],number,rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('incorrect quartile or median')
        if n==1 and row['sd'] is not None:raise ValueError('sample SD requires at least two values')
        if 'x' in groups[row['group']][0]:
            xs=[p['x'] for p in groups[row['group']]]
            u,v=mean(xs),mean(ys)
            xx=fsum((x-u)**2 for x in xs)
            yy=fsum((y-v)**2 for y in ys)
            xy=fsum((x-u)*(y-v) for x,y in zip(xs,ys))
            slope=xy/xx if xx else None
            wanted={'ols_slope':slope,'ols_intercept':v-slope*u if xx else None,
                    'pearson_r':xy/(xx*yy)**.5 if xx and yy else None}
            if any(k not in row or row[k]!=value for k,value in wanted.items()):
                raise ValueError('association changed')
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
    from publication import validate_publication
    validate_publication(root/"04_plot",config,marks,load(root/"01_input/profile.json"))
    used = sorted(i for s in marks["series"] for i in s["source_indices"])
    if used != sorted(keep) or len(marks["series"]) != len(summary):
        raise ValueError("figure lineage differs from kept rows")
    for s, row in zip(marks["series"], summary):
        if s["group"] != row["group"] or any(row[k] != v for k, v in s["summary"].items()):
            raise ValueError("figure summary differs for " + str(row["group"]))
    kind = config.get("kind", "scatter" if config.get("x") else "interval")
    if marks.get("kind") != kind:
        raise ValueError("figure kind mismatch")
    pts=load(root/'02_clean/included.json')
    raw_rows=[r['raw'] for r in load(root/'02_clean/decisions.json')]
    check_source_data(root/'04_plot/source_data.csv',raw_rows,keep,plot_fields(config,list(raw_rows[0])))
    if marks.get('print_review')!=proof(root/'04_plot/figure.svg',config):
        raise ValueError('print review differs from measured SVG')
    if kind=='scatter' and marks.get('overplot')!=overplot(marks['series']):
        raise ValueError('point overlap summary changed')
    for series in marks['series']:
        subset=[p for p in pts if p['group']==series['group']]
        if kind in ('line','ecdf'):
            subset.sort(key=lambda p:p['x' if kind=='line' else 'y'])
        if (series['ids']!=[p['id'] for p in subset] or series['source_indices']!=[p['index'] for p in subset]):
            raise ValueError('figure identity mismatch')
        if kind in ('scatter','line') and (series['x']!=[p['x'] for p in subset] or series['y']!=[p['y'] for p in subset]):
            raise ValueError('figure coordinate mismatch')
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
        review(root / "04_plot/figure.svg", marks,config)


def check_report(root, summary, keep, flow, profile):
    ev = load(root / "05_report/evidence.json")
    if ev.get("summary") != summary or ev.get("indices") != keep or ev.get("flow") != flow:
        raise ValueError("evidence differs from stages")
    if ev.get("input") != profile:
        raise ValueError("evidence input hash differs")
    for key,name in [('sensitivity','02_clean/sensitivity.json'),('comparison','01_input/comparison.json'),
                     ('alignment','01_input/alignment.json')]:
        p=root/name
        if ev.get(key)!=(load(p) if p.is_file() else None):
            raise ValueError('evidence mismatch: '+key)
    review=ev.get('unit_review')
    withheld=review is not None and not review.get('passed')
    if withheld and ('welch' in ev or 'bound_fields' in ev or ev['validation']['passed']):
        raise ValueError('inference exposed for unresolved units')
    if not withheld and not ev.get("validation", {}).get("passed"):
        raise ValueError("validation block not passed")
    text = (root / "05_report/report.md").read_text(encoding="utf8")
    def fmt(v):return 'NA' if v is None else format(v,'.8g')
    cfg=load(root/'config.json')
    chinese=cfg.get('report_language','en')=='zh'
    for row in summary:
        if chinese:
            name=str(row['group']).replace('|',r'\|').replace('\n',' ')
            line='| '+name+' | '+' | '.join(fmt(row[k]) for k in ('n','mean','sd','median','q1','q3','min','max'))+' |'
            if text.splitlines().count(line)!=1:raise ValueError('Chinese report row differs for '+name)
            continue
        expected='- '+str(row['group'])+' — '+', '.join(k+'='+fmt(v) for k,v in row.items() if k!='group')
        if text.splitlines().count(expected)!=1:
            raise ValueError("report differs for group " + str(row["group"]))
    if 'welch' in cfg and not withheld:
        from scipy.stats import ttest_ind
        points=load(root/'02_clean/included.json')
        samples=[[v['y'] for v in points if v['group']==name] for name in cfg['welch']['order']]
        import statistics,math
        from scipy.stats import t
        a,b=samples
        diff=statistics.mean(a)-statistics.mean(b)
        x,y=[statistics.variance(vals)/len(vals) for vals in samples]
        se=math.sqrt(x+y)
        df=(x+y)**2/(x**2/(len(a)-1)+y**2/(len(b)-1))
        half=t.ppf(.975,df)*se
        for k,v in dict(difference=diff,se=se,df=df,lower=diff-half,upper=diff+half).items():
            if not isclose(ev['welch'][k],v,rel_tol=1e-9,abs_tol=1e-12):raise ValueError('Independent Welch '+k+' mismatch')
        if f"Δ={fmt(diff)}, 95% CI [{fmt(diff-half)}, {fmt(diff+half)}]" not in text:
            raise ValueError('Welch text disagrees with observed values')
        stat,prob=ttest_ind(*samples,equal_var=False)
        if not all(isclose(ev['welch'][k],v,rel_tol=1e-9,abs_tol=1e-12) for k,v in [('t',stat),('p',prob)]):
            raise ValueError('Welch results differ from included observations')
    if len(summary)>1 and not chinese and 'welch' not in cfg:
        a,b=summary[:2]
        expected=f"Observed mean difference ({a['group']} minus {b['group']}) = {fmt(a['mean']-b['mean'])} in response units."
        if expected not in text: raise ValueError('report contrast differs')
    from pipeline import report_data
    wanted, expected_ev=report_data(root/'01_input', root/'02_clean', root/'03_analysis',
                                    root/'04_plot', load(root/'config.json'))
    if content_id(ev)!=content_id(expected_ev) or text!=wanted:
        raise ValueError('report text or evidence fields differ from rechecked inputs')
    for rel in expected_ev['files']:
        if not (root / rel).is_file():
            raise ValueError('evidence references missing file '+rel)
    if withheld:
        raise ValueError('Independent Welch withheld: check repeated or missing experimental units, design and group variability. See 05_report/evidence.json unit_review. Descriptive outputs retained.')
    return ev


def verify(root,src=None,cfg=None):
    root = Path(root)
    state = check_checkpoints(root)
    config, identity, profile, snapshot = check_input(root,src,cfg)
    rows, keep = check_clean(root,profile,snapshot,config)
    summary = check_analysis(root, rows)
    check_plot(root, config, summary, keep)
    flow = load(root / "02_clean/flow.json")
    check_report(root, summary, keep, flow, profile)
    return dict(checked=True, submission_ready=src is not None and cfg is not None, stages=len(state), rows=profile.get("n"), kept=len(keep),
                groups=len(summary),originals_checked=src is not None,groups_checked=[r["group"] for r in summary])


if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[2]=='--snapshot-only':
        result=verify(sys.argv[1])
        print('SNAPSHOT ONLY. originals_checked=false. Not eligible for final delivery.')
    elif len(sys.argv)==4:
        result=verify(*sys.argv[1:])
        if not result['originals_checked']:raise SystemExit('Originals required')
        print('PASS originals_checked=true',result['kept'],'observations')
    else:raise SystemExit('verify.py RUN_DIR SOURCE CONFIG or verify.py RUN_DIR --snapshot-only')
