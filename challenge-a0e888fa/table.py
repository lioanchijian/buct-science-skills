"""Map one CSV/TSV or JSON record list to ledger cells, preserving record references."""
import csv, io, json, shutil, sys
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
    if layout.get("format","csv") not in ("csv","tsv","json"):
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
        names.add(m["value"])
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
    return names


def records(path, layout):
    required=layout_fields(layout)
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
        w.writerow(["source", "key", "metric", "value", "unit"])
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
                w.writerow([loc, key, metric, scalar(r[col]), unit])
                chain.write(
                    json.dumps(
                        dict(
                            source=loc,
                            raw_key=raw,
                            key=key,
                            null=r[col] is None,
                            row_id=r[layout["id"]] if "id" in layout else None,
                            column=col, record=n, key_changed=(raw!=parts),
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
    layout = cfg["layout"]
    out.mkdir(parents=True, exist_ok=False)
    src_hash = digest(src)
    count = extract(src, layout, out)
    run(out / "cells.csv", config, out / "audit")
    quality = config_json(out / "audit" / "quality.json")
    if quality["n"] != count * len(layout["measurements"]):
        raise ValueError("lost cells")
    shutil.copyfile(src, out / "source.snapshot")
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
    verify(out)


if __name__ == "__main__":
    process(*map(Path, sys.argv[1:]))
