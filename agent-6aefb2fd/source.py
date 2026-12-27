"""Read the provided snapshot without replacing it by a library copy."""
from pathlib import Path
from collections import Counter
from contextlib import closing
import csv, sqlite3, json, hashlib, math
from decimal import Decimal, InvalidOperation
from bisect import bisect_right


def cell(v):
    return "" if v is None else str(v)


def signature(row):
    """A SQLite NULL is not an empty string, and a text ID is not a number."""
    return tuple((type(v).__name__, v) for v in row)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    Path(path).write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf8"
    )


def read(source, cfg):
    path = Path(source).resolve(strict=True)
    sql = None
    if cfg.get("table"):
        table = cfg["table"]
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("pragma query_only=on")
            db.execute("pragma trusted_schema=off")
            db.execute("BEGIN")
            tables = [
                r[0]
                for r in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                )
            ]
            if table not in tables:
                raise ValueError(f"Choose exact table from {tables}")
            sql = 'SELECT * FROM "' + table.replace('"', '""') + '"'
            cursor = db.execute(sql)
            header = [d[0] for d in cursor.description]
            rows = list(cursor)
            if any(isinstance(v, bytes) for r in rows for v in r):
                raise ValueError("map binary fields to documented text before analysis")
            schema = db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()[0]
        # A hash of the main file would silently miss committed changes still in the WAL.
        content = hashlib.sha256()
        for block in ((sql, schema, header), *rows):
            content.update(json.dumps(block, ensure_ascii=False, allow_nan=False,
                                      separators=(",", ":")).encode("utf8") + b"\n")
        identity = content.hexdigest()
        scope = "committed SQLite query, schema, columns and ordered typed rows (JSON lines)"
    else:
        identity = sha(path)
        scope = "source file bytes"
        with path.open(encoding=cfg.get("encoding", "utf-8-sig"), newline="") as f:
            it = csv.reader(f, delimiter=cfg.get("delimiter", ","), strict=True)
            header = next(it, [])
            rows = list(it)
        if sha(path) != identity:
            raise ValueError("source changed during reading")
    if not header or len(set(header)) != len(header) or "" in header:
        raise ValueError("invalid header")
    if not rows or any(len(r) != len(header) for r in rows):
        raise ValueError("empty or ragged data")
    return (
        [dict(zip(header, r)) for r in rows],
        dict(
            source=path.name,
            sha256=identity,
            hash_scope=scope,
            query=sql,
            fields=header,
            n=len(rows),
            exact_repeats=len(rows) - len(set(map(signature, rows))),
            nulls={k: sum(r[j] is None for r in rows) for j,k in enumerate(header)},
        ),
    )


def fingerprint(path, cfg):
    return read(path, cfg)[1]["sha256"] if cfg.get("table") else sha(path)


class SourceWatch:
    """Connection-local change counters guard intermediate stages, never final acceptance."""
    def __init__(self,stack,retain):
        self.stack=stack
        self.retain=retain
        self.entries={}
        self.snapshots={}

    @staticmethod
    def stamp(f,db):
        # data_version only has meaning for successive reads on this SAME connection.
        stat=f.stat()
        row=db.execute("PRAGMA data_version").fetchone()
        if not row:raise ValueError('SQLite data_version unavailable')
        return (stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,row[0])

    def register(self,key,path,cfg):
        if not path:return None
        path=Path(path)
        if not cfg.get('table'):
            tag=sha(path)
            self.entries[key]=(path,cfg,tag,None,None)
            return tag
        db=self.stack.enter_context(closing(sqlite3.connect(
            path.resolve(strict=True).as_uri()+'?mode=ro',uri=True,isolation_level=None)))
        db.execute("pragma query_only=on")
        db.execute("pragma trusted_schema=off")
        before=self.stamp(path,db)
        data,info=read(path,cfg)
        if self.stamp(path,db)!=before:
            raise ValueError("database changed while reading "+key)
        if self.retain:self.snapshots[key]=(data,info)
        self.entries[key]=(path,cfg,info['sha256'],db,before)
        return info['sha256']

    def check(self):
        for key,(path,cfg,prior,db,stamp) in self.entries.items():
            if db is None:
                if sha(path)!=prior:return False
                continue
            current=self.stamp(path,db)
            if current==stamp:continue
            # File replacement, concurrent changes and edits to this table invalidate reuse.
            if current[:2]!=stamp[:2]:return False
            if fingerprint(path,cfg)!=prior or self.stamp(path,db)!=current:return False
            # A write only to an unrelated table need not discard the result.
            self.entries[key]=(path,cfg,prior,db,current)
        return True


def reconcile(rows, cfg, home, snapshot=None):
    """Compare the full row multiset in a second representation, without joining."""
    other = cfg["mirror"]
    target = Path(home) / other["path"]
    mirror, info = snapshot if snapshot is not None else read(target, other)
    mapping = other.get("map", {k:k for k in rows[0]})
    if (set(mapping) != set(rows[0]) or len(set(mapping.values())) != len(mapping)
            or set(mapping.values()) != set(mirror[0])):
        raise ValueError("mirror.map must be a bijection over all columns")
    numeric = set(other.get("numeric", [cfg[k] for k in ("x", "y") if cfg.get(k) in mapping]))
    nulls = other.get("null_tokens", {})
    if not (numeric | set(nulls)) <= set(mapping):
        raise ValueError("unknown mirror fields")
    def key(row, second):
        values = []
        for k, name in mapping.items():
            v = row[name if second else k]
            if v is None or cell(v) in nulls.get(k, []):
                values.append(None)
            elif k in numeric:
                try:
                    number = Decimal(cell(v).strip().replace("−","-"))
                    values.append(number if number.is_finite() else cell(v))
                except InvalidOperation:
                    values.append(cell(v))
            else:
                values.append(cell(v))
        return tuple(values)
    a = Counter(key(r,False) for r in rows)
    b = Counter(key(r,True) for r in mirror)
    def difference(d):
        return {"n":sum(d.values()), "examples":[
            {"row":[str(v) if v is not None else None for v in k], "count":n}
            for k,n in list(d.items())[:5]]}
    return dict(match=a==b, source_only=difference(a-b), mirror_only=difference(b-a),
                columns=mapping,numeric=sorted(numeric),mirror=info)


def plot_fields(cfg, header):
    used = {cfg[k] for k in ("id", "group", "x", "y") if cfg.get(k)}
    if cfg.get("kind")=="heatmap":
        used=set(cfg["variables"])
        if cfg.get("id"): used.add(cfg["id"])
    return [k for k in header if k in used]


def source_header(fields):
    row_id="source_row"
    while row_id in fields:
        row_id="_"+row_id
    return [row_id]+list(fields)


def write_source_data(path, rows, indices, fields):
    """Minimal plot data: source rows with just the mapped columns, in input order."""
    with Path(path).open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(source_header(fields))
        for i in indices:
            r = rows[i - 1]
            w.writerow([i] + [cell(r[k]) for k in fields])


def check_source_data(path, rows, indices, fields):
    with Path(path).open(encoding="utf8", newline="") as f:
        got = list(csv.reader(f))
    want = [source_header(fields)] + [
        [str(i)] + [cell(rows[i - 1][k]) for k in fields] for i in indices
    ]
    if got != want:
        raise ValueError("source data export differs from input rows")


def validate_axes(c):
    kind=c.get('kind','scatter' if c.get('x') else 'interval')
    if any(k in c for k in ('scale','x_scale','y_scale','logx','logy','log_scale')):
        raise ValueError('Use xscale or yscale explicitly. Valid values are linear and log')
    for k in ('x','y'):
        scale=c.get(k+'scale','linear')
        if scale not in ('linear','log') or (scale=='log' and kind not in ('line','scatter')):
            raise ValueError('Only scatter and line support base-10 log axes')
    if kind!='heatmap':
        missing=c.get('missing',{})
        if not isinstance(missing,dict) or any(k not in ('x','y','id','group') or not c.get(k)
                or not isinstance(v,list) or any(not isinstance(s,str) for s in v) for k,v in missing.items()):
            raise ValueError('Map missing tokens to active x, y, group or id fields as string lists')


def prepare(rows, c):
    """Keep duplicates unless the work order specifies exact-row deduplication."""
    validate_axes(c)
    fields = [k for k in ("x", "y") if c.get(k)]
    if "y" not in fields:
        raise ValueError("set y")
    if c.get("kind") in ("line","scatter") and not c.get("x"):
        raise ValueError("line and scatter require x")
    required = [c[k] for k in fields + ["group", "id"] if c.get(k)]
    absent = set(required) - set(rows[0])
    if absent:
        raise ValueError("unmapped fields: " + str(sorted(absent)))
    seen = {}
    good = []
    log = []
    for i, r in enumerate(rows, 1):
        coord = dict(index=i, id=cell(r[c["id"]]) if c.get("id") else str(i))
        group = cell(r[c["group"]]) if c.get("group") else "All"
        reasons = []
        if group.strip() in c.get('missing',{}).get('group',[]):
            group=''
        if not group.strip():
            reasons.append("missing group")
        if not coord["id"].strip() or coord["id"].strip() in c.get('missing',{}).get('id',[]):
            reasons.append("missing id")
        p = dict(coord, group=group)
        for key in fields:
            raw = cell(r[c[key]]).strip()
            if not raw or raw in c.get("missing", {}).get(key, []):
                reasons.append(key + ":missing")
                continue
            try:
                value = float(raw.replace("−", "-"))
                if not math.isfinite(value):
                    raise ValueError
            except ValueError:
                reasons.append(key + ":invalid")
                continue
            lo, hi = c.get("limits", {}).get(key, [None, None])
            if (lo is not None and value < lo) or (hi is not None and value > hi):
                reasons.append(key + ":outside declared bounds")
            p[key] = value
        prior = seen.setdefault(signature(r.values()), i)
        if prior != i and c.get("dedup_exact", False):
            reasons.append("exact duplicate")
        if not reasons:
            for axis in fields:
                if c.get(axis+'scale')=='log' and p[axis]<=0:
                    raise ValueError('Log axis needs positive values. Check '+axis+' at source row '+str(i))
            good.append(p)
        log.append(
            dict(
                coord,
                raw=r,
                group=group,
                x=p.get("x"),
                prior=prior if prior != i else None,
                issues=reasons,
                action="exclude" if reasons else "keep",
            )
        )
    if not good:
        raise ValueError("no usable records: " + str(Counter(s for e in log for s in e["issues"])))
    if c.get("kind") == "line":
        # Missing y at an observed x is a break, not an interpolated observation.
        # An unlocatable missing x makes continuity unknowable for the group.
        max_gap=c.get("max_gap")
        if max_gap is not None and (not math.isfinite(max_gap) or max_gap<=0):
            raise ValueError("max_gap must be positive and finite")
        for name in {p["group"] for p in good}:
            pts=sorted((p for p in good if p["group"]==name),key=lambda p:p["x"])
            excluded=[r["x"] for r in log if r["action"]=="exclude" and
                      r["issues"]!=["exact duplicate"] and (r["group"]==name or not r["group"].strip())]
            observed={p["x"] for p in pts}
            gaps=sorted(x for x in excluded if x is not None and x not in observed)
            unknown=None in excluded
            for j,p in enumerate(pts):
                p["break_before"]=False
                if j:
                    u,v=pts[j-1]["x"],p["x"]
                    p["break_before"]=(unknown or bisect_right(gaps,u)!=bisect_right(gaps,v)
                                      or (max_gap is not None and v-u>max_gap))
    return good, log


def by_group(points, c):
    groups = {}
    for p in points:
        groups.setdefault(p["group"], []).append(p)
    order = c.get("order", sorted(groups))
    if len(order) != len(groups) or set(order) != set(groups):
        raise ValueError("category order differs from actual groups")
    return [(k, groups[k]) for k in order]
