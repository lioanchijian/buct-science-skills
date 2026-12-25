"""Cell-level audit engine 2.6. Python 3.9+, standard library."""
import csv, io, json, sys, re, hashlib, unicodedata, shutil
from pathlib import Path
from decimal import Decimal as D, localcontext, Inexact, InvalidOperation
from collections import Counter, defaultdict
from storage import check_rule,repair,relations,code_spelling,decode_text,representative,uncertainty_parts,repair_half

def convert(v, scale, offset):
    with localcontext() as ctx:
        ctx.prec = 100
        ctx.traps[Inexact] = True
        return v * scale + offset


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def token(x):
    return unicodedata.normalize("NFC", x.strip()).replace("µ", "μ")


def number(s):
    s = str(s).strip().replace("−", "-")
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", s):
        raise ValueError(s)
    try:
        d = D(s)
    except InvalidOperation as e:
        raise ValueError(s) from e
    if abs(d.adjusted()) > 500:
        raise ValueError(s)
    return d


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate configuration key")
    return obj


def nonfinite(token):
    raise ValueError("invalid JSON constant: "+token)


def config_json(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique, parse_float=str,
        parse_constant=nonfinite
    )


def validate(rules):
    if not isinstance(rules,dict) or not rules: raise ValueError("empty dictionary")
    for name, m in rules.items():
        options={"units","target","decimal","codes","numeric_codes","missing_labels","ref","repair",
                 "min","max","open_min","open_max","allowed","integer","plusminus","half_unit","half_codes"}
        if not isinstance(m,dict) or set(m)-options:
            raise ValueError("unknown metric options: "+name)
        if 'half_unit' in m and token(m['half_unit']) not in {token(k) for k in m['units']}:raise ValueError('unknown uncertainty unit')
        if 'half_codes' in m and not isinstance(m['half_codes'],dict):raise ValueError('uncertainty codes must be a mapping')
        if "ref" in m and (not isinstance(m["ref"],str) or not m["ref"].strip()):
            raise ValueError("empty reference: "+name)
        for k in ("open_min","open_max","numeric_codes","integer"):
            if k in m and type(m[k]) is not bool: raise ValueError("expected boolean "+name+"."+k)
        if "plusminus" in m and m["plusminus"] not in ("hold","center"):
            raise ValueError("plusminus must be hold or center: "+name)
        for k in ("min","max"):
            if m.get("open_"+k) and k not in m: raise ValueError("missing "+name+"."+k)
            if k in m: number(m[k])
        if "allowed" in m:
            if not isinstance(m["allowed"],list) or not m["allowed"]: raise ValueError("empty domain "+name)
            for a in m["allowed"]: number(a)
        if not isinstance(m.get("codes",{}),dict) or any(k!=k.strip() for k in m.get("codes",{})):
            raise ValueError("codes must be an object of trimmed tokens")
        if "missing_labels" in m and (not isinstance(m["missing_labels"],list) or
                not all(isinstance(v,str) and v for v in m["missing_labels"])):
            raise ValueError("invalid missing labels: "+name)
        if not name.strip() or not m["units"] or not isinstance(m["target"], str):
            raise ValueError("invalid metric: " + name)
        if m.get("decimal", ".") not in (".", ","):
            raise ValueError("unsupported decimal separator: " + name)
        if len({token(k) for k in m["units"]}) != len(m["units"]):
            raise ValueError("unit alias collision: " + name)
        for pair in m["units"].values():
            if not isinstance(pair,list) or len(pair)!=2:
                raise ValueError("units require [scale, offset]: "+name)
            scale,offset=pair
            if not number(scale):
                raise ValueError("zero scale: " + name)
            number(offset)
        if "min" in m and "max" in m:
            lo,hi=number(m["min"]),number(m["max"])
            if lo>hi or (lo==hi and (m.get('open_min') or m.get('open_max'))):
                raise ValueError("empty or inverted bounds: " + name)
        for label in m.get("codes", {}).values():
            if (not isinstance(label,str) or not label.strip() or label=="ok" or "|" in label
                or label.startswith("relation:")):
                raise ValueError("reserved code in: " + name)
        numeric={}
        if m.get('numeric_codes'):
            for key,label in m.get('codes',{}).items():
                try: value=parse_value(code_spelling(key,m),m)
                except ValueError: continue
                if numeric.setdefault(value,label)!=label:
                    raise ValueError('ambiguous numeric sentinel: '+name)
        check_rule(m)


def parse_value(s, m):
    if m.get("decimal") == ",":
        if "." in s:
            raise ValueError("ambiguous decimal")
        s = s.replace(",", ".")
    return number(s)


def sentinel(v, m):
    if m.get("numeric_codes"):
        for code, label in m.get("codes", {}).items():
            try:
                if parse_value(code_spelling(code, m), m) == v:
                    return label
            except ValueError:
                continue
    return None


def assess(r, rules):
    m = rules.get(r["metric"])
    r.update(rule_ref="", normalized="", scale="", offset="", steps="",
             parsed_value=r["value"].strip(),parsed_unit=r["unit"].strip(),
             repair_ref="",repairs="[]", limit_op="",limit_value="",uncertainty_half="")
    if not m:
        return "unknown_metric", "", ""
    if r.get("half_column") and not m.get("plusminus"):
        raise ValueError("declare plusminus center or hold for a mapped uncertainty: "+r["metric"])
    r["rule_ref"] = m.get("ref", "metrics/" + r["metric"])
    s,unit,steps,blocked=repair(r["value"],r["unit"],m)
    hm=dict(m,codes=m.get('half_codes',m.get('codes',{})))
    spread,half_blocked=repair_half(r,m.get('half_unit',unit),hm,steps)
    r.update(parsed_value=s,parsed_unit=unit,repair_ref=m.get('repair',{}).get('ref','') if steps else '',
             repairs=json.dumps(steps,ensure_ascii=False,separators=(',',':')))
    u = token(unit)
    units = {token(k): v for k, v in m["units"].items()}
    flags = []
    half_src = None
    if u not in units:
        flags.append("unknown_unit")
    if blocked:
        flags.append(blocked)
    elif s in m.get("codes", {}):
        flags.append(m["codes"][s])
    elif not s:
        flags.append("missing")
    elif s.startswith(("<", ">", "≤", "≥")):
        flags.append("censored")
        op=re.match(r'<=|>=|[<>≤≥]',s)[0]
        bound=s[len(op):].strip()
        try:
            limit=parse_value(bound,m)
            if bound in m.get("codes",{}) or sentinel(limit,m):
                raise ValueError("threshold is a sentinel")
        except ValueError:
            flags.append("invalid_limit")
        else:
            if u in units:
                a,b=map(number,units[u])
                op={"≤":"<=","≥":">="}.get(op,op)
                if a<0: op=op.translate(str.maketrans("<>","><"))
                r.update(limit_op=op,limit_value=format(convert(limit,a,b),"f"))
    else:
        split=uncertainty_parts(s,m)
        if split=="invalid":
            flags.append("parse_error")
        elif split and split[0] in m.get("codes",{}):
            flags.append(m["codes"][split[0]])
        elif split and split[1] in m.get("codes",{}):
            flags.append("missing_half")
        else:
            try:
                v = parse_value(split[0] if split else s, m)
                hval = parse_value(split[1], m) if split else None
            except ValueError:
                flags.append("parse_error")
            else:
                code=sentinel(v,m)
                if split and code:
                    flags.append(code)
                elif split and sentinel(hval,m):
                    flags.append("missing_half")
                elif split and hval < 0:
                    flags.append("parse_error")
                elif split and m["plusminus"]=="hold":
                    flags.append("uncertainty")
                else:
                    half_src = hval
                    r["normalized"] = str(v)
                    if code: flags.append(code)
    if r.get("half_column") and not flags:
        if half_src is not None: flags.append("ambiguous_half")
        elif half_blocked:flags.append("invalid_half")
        elif not spread or spread in hm.get("codes",{}): flags.append("missing_half")
        else:
            try:
                half_src=parse_value(spread,m)
                if sentinel(half_src,hm): flags.append("missing_half")
                elif half_src<0: flags.append("invalid_half")
                elif m["plusminus"]=="hold": flags.append("uncertainty")
            except ValueError:
                flags.append("invalid_half")
    if flags:
        return "|".join(flags), "", m["target"]
    scale, offset = map(number, units[u])
    r.update(scale=str(scale), offset=str(offset))
    ops = []
    if r["value"].strip() != r["value"]:
        ops.append("trim")
    if "−" in s:
        ops.append("minus")
    if "," in s:
        ops.append("decimal_comma")
    if "e" in s.lower():
        ops.append("exponent")
    if half_src is not None:
        ops.append("uncertainty")
    if unit != u or r['unit']!=r['unit'].strip():
        ops.append("unit_normalize")
    if u != token(m["target"]):
        ops.append("unit_map")
    if (scale, offset) != (1, 0):
        ops.append("affine")
    r["steps"] = "|".join(ops)
    if half_src is not None:
        scale_half=number(units[token(m['half_unit'])][0]) if r.get('half_column') and 'half_unit' in m else scale
        r["uncertainty_half"] = format(convert(half_src,scale_half.copy_abs(),D(0)), "f")
    x = convert(v, scale, offset)
    if "min" in m and (x < number(m["min"]) or (m.get("open_min") and x == number(m["min"]))):
        flags.append("below_min")
    if "max" in m and (x > number(m["max"]) or (m.get("open_max") and x == number(m["max"]))):
        flags.append("above_max")
    if "allowed" in m and x not in map(number, m["allowed"]):
        flags.append("domain")
    if m.get("integer") and x != x.to_integral_value():
        flags.append("noninteger")
    return "|".join(flags) or "ok", format(x, "f"), m["target"]


def run(src, config, out):
    source_hash,rule_hash = digest(src),digest(config)
    cfg = config_json(config)
    rules = cfg["metrics"]
    validate(rules)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError("use a fresh output directory")
    fields = "source key metric value unit".split()
    rows, groups, seen = [], defaultdict(list), set()
    text, source_encoding = decode_text(src)
    with io.StringIO(text, newline="") as f:
        reader = csv.DictReader(f, strict=True)
        optional=["half_column","half_value","half_kind","half_ref"]
        if reader.fieldnames in (fields+optional,fields+optional+['source_id']): fields+=optional
        if reader.fieldnames==fields+['source_id']:fields.append('source_id')
        if reader.fieldnames != fields:
            raise ValueError("expected " + ",".join(fields))
        for r in reader:
            if None in r or None in r.values():
                raise ValueError("ragged CSV")
            loc = r["source"]
            if not loc.strip() or loc in seen:
                raise ValueError("need unique cell locator: " + loc)
            seen.add(loc)
            if any(r.get(k) for k in optional) and not all(r.get(k,"").strip() for k in ("half_column","half_kind","half_ref")):
                raise ValueError("incomplete uncertainty metadata: "+loc)
            qc, x, u = assess(r, rules)
            r.update(qc=qc, candidate=x, target=u, action="hold", link="", clean="")
            rows.append(r)
            if not r["key"].strip():
                r["qc"] = "missing_key|" + qc if qc != "ok" else "missing_key"
            else:
                groups[r["key"], r["metric"]].append(r)
    events=relations(rows,cfg.get('relations',[]))
    for g in groups.values():
        valid = [r for r in g if r["qc"] == "ok"]
        identities={(D(r["candidate"]), D(r["uncertainty_half"]) if r["uncertainty_half"] else None,
                     r.get("half_kind","")) for r in valid}
        if len(g) > 1:
            anchor = min(valid or g, key=representative)["source"]
            for r in g:
                r["link"] = anchor
        if len(identities) > 1:
            for r in valid:
                r["action"] = "conflict"
        elif valid:
            first = min(valid, key=representative)
            first.update(action="keep", clean=first["candidate"])
            for r in valid:
                if r is not first:
                    r.update(action="duplicate", link=first["source"])
    out.mkdir(parents=True, exist_ok=True)
    for p, name in [(src, "cells.csv"), (config, "rules.json"), (Path(__file__), "audit.py")]:
        if p.resolve() != (out / name).resolve():
            shutil.copyfile(p, out / name)
    for name in ('storage.py','verify.py'):
        shutil.copyfile(Path(__file__).with_name(name),out/name)
    if (source_hash,rule_hash)!=(digest(out/"cells.csv"),digest(out/"rules.json")):
        raise ValueError("source or dictionary changed during execution")
    (out/'relations.json').write_text(json.dumps(events,ensure_ascii=False,indent=2),encoding='utf8')
    clean_cols="source key metric clean target".split()
    if "half_column" in fields or any(r['uncertainty_half'] for r in rows):
        clean_cols+=["uncertainty_half"]
    if "half_column" in fields: clean_cols+=["half_kind","half_ref"]
    for name, data, cols in [
        (
            "ledger",
            rows,
            fields
            + " qc candidate target action link clean rule_ref normalized scale offset steps parsed_value parsed_unit repair_ref repairs limit_op limit_value uncertainty_half".split(),
        ),
        (
            "clean",
            [r for r in rows if r["action"] == "keep"],
            clean_cols,
        ),
    ]:
        with (out / (name + ".csv")).open("w", encoding="utf8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(data)

    def read(name):
        with (out / name).open(encoding="utf8", newline="") as f:
            return list(csv.DictReader(f))

    log, clean = read("ledger.csv"), read("clean.csv")
    expected = [
        {k: r[k] for k in clean_cols}
        for r in log
        if r["action"] == "keep"
    ]
    if (
        rows != log
        or len({(r["key"], r["metric"]) for r in clean}) != len(clean)
        or clean != expected
    ):
        raise ValueError("on-disk reconciliation failed")

    def summary(g):
        blanks = sum(not r["value"].strip() for r in g)
        def missing(r):
            labels=rules.get(r['metric'],{}).get('missing_labels',["missing"])
            return not r["value"].strip() or bool(set(r["qc"].split("|"))&set(labels))
        missing_n=sum(missing(r) for r in g)
        return dict(
            n=len(g),
            actions=dict(Counter(r["action"] for r in g)),
            raw_blank=blanks,
            raw_blank_rate=blanks / len(g) if g else None,
            missing=missing_n,missing_rate=missing_n/len(g) if g else None,
            usable=sum(r['action']=='keep' for r in g),
            uncertainty_kept=sum(r['action']=='keep' and r['uncertainty_half']!='' for r in g),
            uncertainty_missing=sum('missing_half' in r['qc'].split('|') for r in g),
            quantified_limits=sum(bool(r["limit_op"]) for r in g),
            duplicate_groups=len({(r["key"],r["metric"]) for r in g if r["action"]=="duplicate"}),
            explicitly_repaired=sum(r['repairs']!='[]' and r['action']=='keep' for r in g),
            conflicts=len({(r["key"], r["metric"]) for r in g if r["action"] == "conflict"}),
            converted_kept=sum("affine" in r["steps"] and r["action"] == "keep" for r in g),
            issues=dict(Counter(q for r in g for q in r["qc"].split("|") if q != "ok")),
            changed_kept=sum(
                r["action"] == "keep" and (r["value"], r["unit"]) != (r["clean"], r["target"])
                for r in g
            ),
        )

    stats = summary(log)
    by = defaultdict(list)
    for name in rules:
        by[name] = []
    for r in log:
        by[r["metric"]].append(r)
    stats.update(
        by_metric={k: summary(v) for k, v in by.items()},
        duplicate_key_groups=sum(len(g) > 1 for g in groups.values()),
        relation_checks=dict(Counter(e['status'] for e in events)),
        engine='2.6',
        source_encoding=source_encoding,
        empty=not log,
        python=sys.version.split()[0],
        sha256={
            k: digest(out / k)
            for k in ["cells.csv", "rules.json", "audit.py", "storage.py", "verify.py",
                      "ledger.csv", "clean.csv","relations.json"]
        },
    )
    (out / "quality.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(stats["n"], stats["actions"], stats["issues"])


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
