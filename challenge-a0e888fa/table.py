"""Map a delimited table, JSON list or frozen SQLite table to traceable cells."""
import csv, io, json, shutil, sqlite3, sys, math
from contextlib import closing
from pathlib import Path
from audit import run, config_json, digest, unique, nonfinite
from storage import decode_text


def layout_fields(layout):
    keys = layout["keys"]
    measures = layout["measurements"]
    if not isinstance(keys,list) or not keys or not all(isinstance(k,str) and k.strip() for k in keys) or len(set(keys))!=len(keys):
        raise ValueError("declare distinct key columns")
    if not isinstance(measures,list) or not measures:
        raise ValueError("measurements must be a nonempty list")
    if layout.get("format","csv") not in ("csv","tsv","json","sqlite"):
        raise ValueError("unsupported source format")
    if "table" in layout and (not isinstance(layout["table"],str) or not layout["table"].strip()):
        raise ValueError("table label must be nonempty")
    names=set(keys)
    if "id" in layout: names.add(layout["id"])
    for col,aliases in layout.get("aliases",{}).items():
        if col not in keys or not isinstance(aliases,dict) or not all(
                a.strip() and isinstance(b,str) and b.strip() for a,b in aliases.items()):
            raise ValueError("invalid key alias "+col)
    for m in measures:
        supported={"value","metric","metric_column","unit","unit_column","half_column","half_kind","half_ref"}
        if not isinstance(m,dict) or set(m)-supported:
            raise ValueError("unrecognized measurement mapping: "+str(m))
        names.add(m["value"])
        if any(k.startswith("half_") for k in m):
            if ({k for k in m if k.startswith("half_")}!={"half_column","half_kind","half_ref"}
                    or not all(isinstance(m.get(k),str) and m[k].strip() for k in ("half_column","half_kind","half_ref"))):
                raise ValueError("cite the half_column, half_kind and half_ref for separate uncertainty")
            names.add(m["half_column"])
        for attr in ("metric","unit"):
            if (attr in m)==(attr+"_column" in m):
                raise ValueError("specify one literal or column per "+attr)
            if attr+"_column" in m: names.add(m[attr+"_column"])
            elif not isinstance(m[attr],str):
                raise ValueError("metric and unit literals must be strings")
    if any(not isinstance(s,str) or not s.strip() for s in names):
        raise ValueError("empty source column")
    if len({m['value'] for m in measures})!=len(measures):
        raise ValueError("measurement repeated")
    extra=[m["half_column"] for m in measures if "half_column" in m]
    protected=set(keys)|{layout.get('id')}|{m.get(k) for m in measures for k in ("value","metric_column","unit_column")}
    if len(extra)!=len(set(extra)) or protected.intersection(extra):
        raise ValueError("uncertainty column must be distinct from keys, measurements, units and other half columns")
    return names


class SQLiteRow(dict):
    """Only text and None flow into the measurement engine. Keep storage evidence separately."""


def check_snapshot(path):
    for suffix in ('-wal','-journal'):
        related=Path(str(path)+suffix)
        if related.exists() and related.stat().st_size:
            raise ValueError("use a frozen SQLite backup including committed writes, not a database with a live journal")


def database_records(path,layout,needed):
    table=layout.get('table')
    if not table: raise ValueError("set layout.table to an ordinary SQLite table")
    check_snapshot(path)
    def ident(value): return '"'+value.replace('"','""')+'"'
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        spec=db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone()
        if not spec or not (spec[0] or '').lstrip().upper().startswith('CREATE TABLE'):
            raise ValueError("select one existing ordinary table, not a view or virtual table")
        schema=list(db.execute('PRAGMA table_info('+ident(table)+')'))
        fields=[s[1] for s in schema]
        primary=[s[1] for s in sorted(schema,key=lambda s:s[5]) if s[5]]
        order=layout.get('order_by',primary or ([layout['id']] if 'id' in layout else []))
        if not isinstance(order,list) or not order or not all(isinstance(k,str) and k in fields for k in order) or len(order)!=len(set(order)):
            raise ValueError("provide order_by with existing unique, nonempty ordering columns")
        if needed-set(fields):raise ValueError("unmapped SQLite fields: "+str(sorted(needed-set(fields))))
        columns=[s for s in fields if layout.get("preserve_columns") or s in needed or s in order]
        ordered=', '.join(map(ident,order))
        table_sql=ident(table)
        if db.execute('SELECT 1 FROM '+table_sql+' GROUP BY '+ordered+' HAVING count(*)>1 LIMIT 1').fetchone():
            raise ValueError("ambiguous SQLite order_by values")
        query='SELECT '+', '.join(map(ident,columns))+' FROM '+table_sql+' ORDER BY '+ordered
        key_types={}
        for values in db.execute(query):
            row=SQLiteRow()
            types={}
            for k,v in zip(columns,values):
                if type(v) not in (type(None),int,float,str) or isinstance(v,float) and not math.isfinite(v):
                    raise ValueError("unsupported BLOB or nonfinite number in "+k)
                if isinstance(v,str) and '\x00' in v: raise ValueError('NUL in '+k)
                if k in order and (v is None or not str(v).strip()): raise ValueError('empty SQLite order key '+k)
                types[k]={type(None):'null',int:'integer',float:'real',str:'text'}[type(v)]
                if v is not None and (k in order or k in layout['keys'] or k==layout.get('id')):
                    if key_types.setdefault(k,types[k])!=types[k]:
                        raise ValueError("mixed SQLite key storage classes. Resolve explicitly for "+k)
                row[k]=None if v is None else str(v)
            row.provenance=dict(storage=types,order_by={k:row[k] for k in order})
            yield row
    check_snapshot(path)


def records(path, layout):
    required=layout_fields(layout)
    if layout.get('format')=='sqlite':
        yield from database_records(path,layout,required)
        return
    text,_=decode_text(path, layout.get("encoding"))
    with io.StringIO(text, newline="") as f:
        if layout.get("format") == "json":
            obj = json.load(f, parse_int=str, parse_float=str, object_pairs_hook=unique,parse_constant=nonfinite)
            for k in layout.get("path", []):
                obj = obj[k]
            if not isinstance(obj, list):
                raise ValueError("expected record list")
            for r in obj:
                if not isinstance(r, dict) or not required<=set(r):
                    raise ValueError("expected record with all mapped fields")
                yield r
        else:
            default="\t" if layout.get("format")=="tsv" else ","
            reader = csv.reader(f, delimiter=layout.get("delimiter", default), strict=True)
            cols=next(reader,[])
            if not cols or any(not k.strip() for k in cols) or len(set(cols)) != len(cols):
                raise ValueError("empty or repeated header")
            if required-set(cols):
                raise ValueError("unmapped columns: "+str(sorted(required-set(cols))))
            for r in reader:
                if len(r)!=len(cols):
                    raise ValueError("empty or uneven record near physical line "+str(reader.line_num))
                yield dict(zip(cols,r))


def scalar(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("flatten nested or Boolean fields explicitly")
    return value


def extract(src, layout, out):
    tag = layout.get("table", src.name)
    n = 0
    with (out / "cells.csv").open("w", encoding="utf8", newline="") as dst, (
        out / "lineage.jsonl"
    ).open("w", encoding="utf8") as chain:
        w = csv.writer(dst)
        separate=any("half_column" in m for m in layout["measurements"])
        columns=["half_column","half_value","half_kind","half_ref"] if separate else []
        if "id" in layout:columns.append("source_id")
        w.writerow(["source", "key", "metric", "value", "unit"]+columns)
        for n, r in enumerate(records(src, layout), 1):
            raw = [scalar(r[k]) for k in layout["keys"]]
            parts = [
                layout.get("aliases", {}).get(k, {}).get(v, v) for k, v in zip(layout["keys"], raw)
            ]
            key = (
                json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
                if all(v.strip() for v in parts) and all(v.strip() for v in raw)
                else ""
            )
            for spec in layout["measurements"]:
                col = spec["value"]

                def choose(k):
                    if (k in spec) == (k + "_column" in spec):
                        raise ValueError("choose literal or column for " + k)
                    return spec[k] if k in spec else scalar(r[spec[k + "_column"]])

                metric = choose("metric")
                unit = choose("unit")
                loc = json.dumps([tag, n, col], ensure_ascii=False, separators=(",", ":"))
                detail={}
                if "half_column" in spec:
                    h=spec["half_column"]
                    detail=dict(half_column=h,half_value=scalar(r[h]),half_kind=spec["half_kind"],
                                half_ref=spec["half_ref"],half_null=r[h] is None)
                if isinstance(r,SQLiteRow): detail['sqlite']=r.provenance
                if 'id' in layout:detail['source_id']=scalar(r[layout['id']])
                w.writerow([loc, key, metric, scalar(r[col]), unit]+[detail.get(k,"") for k in columns])
                detail.pop('source_id',None)
                chain.write(
                    json.dumps(
                        dict(
                            source=loc,
                            raw_key=raw,
                            key=key,
                            null=r[col] is None,
                            row_id=r[layout["id"]] if "id" in layout else None,
                            column=col, record=n, key_changed=(raw!=parts),**detail,
                        ),
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    return n


def process(src, config, out):
    from review import export_batch
    from verify import verify
    config_hash=digest(config)
    cfg = config_json(config)
    if cfg.get('review_required'):raise ValueError('Review field mappings and measurement dictionary before running')
    layout = cfg["layout"]
    out.mkdir(parents=True, exist_ok=False)
    src_hash = digest(src)
    if layout.get("format")=="sqlite":
        check_snapshot(src)
        shutil.copyfile(src,out/"source.snapshot")
        check_snapshot(src)
        count=extract(out/"source.snapshot",layout,out)
    else:
        count = extract(src, layout, out)
    run(out / "cells.csv", config, out / "audit")
    quality = config_json(out / "audit" / "quality.json")
    if quality["n"] != count * len(layout["measurements"]):
        raise ValueError("lost cells")
    if layout.get('format')!='sqlite':
        shutil.copyfile(src, out / "source.snapshot")
    else: check_snapshot(src)
    if src_hash!=digest(out/"source.snapshot") or digest(src)!=src_hash or (
            config_hash!=digest(config) or digest(out/"audit/rules.json")!=config_hash):
        raise ValueError("source or dictionary changed during run")
    for filename in ["table.py", "audit.py", "verify.py", "storage.py", "review.py"]:
        shutil.copyfile(Path(__file__).with_name(filename), out / filename)
    report = dict(
        records=count,
        expected_cells=quality["n"],
        source_file=src.name,
        sha256=src_hash,
        lineage_sha256=digest(out / "lineage.jsonl"),
        table=layout.get("table", src.name),
    )
    export_batch(out,report,cfg)
    (out / "manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    verify(out,src,config)


def inspect_table(src,dest,encoding=None,delimiter=None):
    """Create a review-only draft for a delimited source, without guessing significance or units."""
    from storage import INVISIBLE
    text,codec=decode_text(src,encoding)
    sep=delimiter or ('\t' if src.suffix.lower()=='.tsv' else ',')
    reader=csv.reader(io.StringIO(text,newline=''),delimiter=sep,strict=True)
    names=next(reader,[])
    if not names or any(not k.strip() for k in names) or len(names)!=len(set(names)):
        raise ValueError('Expected unique non-empty column names')
    stats=[dict(column=k,blank=0,examples=[],invisible_cells=0,first_affected_records=[],
                header_invisible=any(ord(c) in INVISIBLE for c in k)) for k in names]
    n=0
    for n,row in enumerate(reader,1):
        if len(row)!=len(names):raise ValueError('Uneven row '+str(n))
        for col,value in zip(stats,row):
            if not value.strip():col['blank']+=1
            elif len(col['examples'])<3 and value not in col['examples']:col['examples'].append(value)
            if any(ord(c) in INVISIBLE for c in value):
                col['invisible_cells']+=1
                if len(col['first_affected_records'])<5:col['first_affected_records'].append(n)
    draft=dict(review_required=True,inspection=dict(records=n,sha256=digest(src),columns=stats),
               layout=dict(table=src.name,encoding=codec,delimiter=sep,keys=[],measurements=[]),metrics={})
    with dest.open('x',encoding='utf8') as f:json.dump(draft,f,ensure_ascii=False,indent=2)
    return draft


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('rules',type=Path,nargs='?')
    parser.add_argument('output',type=Path,nargs='?')
    parser.add_argument('--init',type=Path,help='Write a review-only CSV/TSV plan to a new file')
    parser.add_argument('--encoding')
    parser.add_argument('--delimiter')
    args=parser.parse_args()
    if args.init and not args.rules:
        result=inspect_table(args.source,args.init,args.encoding,args.delimiter)
        print('Review required:',result['inspection']['records'],'records')
    elif args.output and not (args.init or args.encoding or args.delimiter):
        process(args.source,args.rules,args.output)
    else:parser.error('Use SOURCE RULES OUTPUT, or SOURCE --init DRAFT.json')
