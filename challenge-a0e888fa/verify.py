"""Read-only verification. Fraction arithmetic is independent of the Decimal cleaning path."""
import csv, json, sys, hashlib, re
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path
import unicodedata
from storage import repair


def require(condition, detail):
    if not condition:
        raise ValueError("audit mismatch: " + str(detail))


def frac(value,m):
    s=str(value).strip().replace('−','-')
    if m.get('decimal')==',':
        if '.' in s: raise ValueError('decimal')
        s=s.replace(',','.')
    if not re.fullmatch(r'[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?',s):
        raise ValueError('syntax')
    mantissa,_,power=s.lower().partition('e')
    parts=mantissa.lstrip('+-').split('.')
    digits=''.join(parts)
    adjusted=int(power or '0')-(len(parts[-1]) if len(parts)==2 else 0)+max(0,len(digits.lstrip('0'))-1)
    if abs(adjusted)>500: raise ValueError('exponent')
    return F(s)


def norm(s): return unicodedata.normalize('NFC',s.strip().replace('µ','μ'))


def classify(r,rules):
    m=rules.get(r['metric'])
    if not m: return ['unknown_metric'],None
    text,u,trace,blocked=repair(r['value'],r['unit'],m)
    require((text,u,trace)==(r['parsed_value'],r['parsed_unit'],json.loads(r['repairs'])),r['source']+' operation log')
    require(r['rule_ref']==m.get('ref','metrics/'+r['metric']),r['source']+' rule')
    require(r['repair_ref']==(m.get('repair',{}).get('ref','') if trace else ''),r['source']+' evidence')
    require(r['target']==m['target'],r['source']+' target')
    factors={norm(k):pair for k,pair in m['units'].items()}
    flags=[] if norm(u) in factors else ['unknown_unit']
    if blocked: flags.append(blocked)
    elif text in m.get('codes',{}): flags.append(m['codes'][text])
    elif not text: flags.append('missing')
    elif text.startswith(('<','>','≤','≥')): flags.append('censored')
    else:
        try: val=frac(text,m)
        except ValueError: flags.append('parse_error')
        else:
            if m.get('numeric_codes'):
                for k,reason in m.get('codes',{}).items():
                    try: code=frac(k,m)
                    except ValueError: continue
                    if val==code:
                        flags.append(reason)
                        break
    if flags:return flags,None
    a,b=factors[norm(u)]
    v=val*F(a)+F(b)
    if 'min' in m and (v<F(m['min']) or (v==F(m['min']) and m.get('open_min'))):flags.append('below_min')
    if 'max' in m and (v>F(m['max']) or (v==F(m['max']) and m.get('open_max'))):flags.append('above_max')
    if 'allowed' in m and v not in map(F,m['allowed']): flags.append('domain')
    if m.get('integer') and v.denominator!=1:flags.append('noninteger')
    return flags,v


def verify_qc(log,cfg,events):
    decisions={}
    index=defaultdict(dict)
    for r in log:
        loc=r['source']
        flags,v=classify(r,cfg['metrics'])
        if not r['key'].strip(): flags.insert(0,'missing_key')
        decisions[loc]=flags,v
        if cfg.get('relations'):
            table,row,col=json.loads(loc)
            index[table,row][col]=loc
    expected=[]
    holds=defaultdict(list)
    for spec in cfg.get('relations',[]):
        for row in index.values():
            a,b=row[spec['left']],row[spec['right']]
            (fa,x),(fb,y)=decisions[a],decisions[b]
            state='unavailable'
            if not fa and not fb:
                cmp=(x>y)-(x<y)
                state='pass' if cmp in {'<=':(-1,0),'<':(-1,),'==':(0,),'>=':(0,1),'>':(1,)}[spec['op']] else 'fail'
                if state=='fail':
                    for loc in (a,b):holds[loc].append('relation:'+spec['id'])
            expected.append(dict(rule=spec['id'],ref=spec['ref'],left=a,right=b,op=spec['op'],status=state))
    require(events==expected,'cross-column checks')
    for r in log:
        loc=r['source']
        flags,v=decisions[loc]
        require(r['qc']==('|'.join(flags+holds[loc]) or 'ok'),loc+' qc')
        require((v is None and r['candidate']=='') or (v is not None and F(r['candidate'])==v),loc+' candidate')


def verify(p):
    def load(name):
        with (p / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, strict=True))

    q = json.loads((p / "quality.json").read_text(encoding="utf8"))
    for filename in ["cells.csv", "rules.json", "audit.py","storage.py","verify.py",
                     "ledger.csv", "clean.csv","relations.json"]:
        require(
            hashlib.sha256((p / filename).read_bytes()).hexdigest() == q["sha256"][filename],
            filename,
        )
    cfg=json.loads((p/"rules.json").read_text(encoding="utf-8-sig"),parse_float=str)
    rules=cfg["metrics"]
    raw, log, clean = map(load, ["cells.csv", "ledger.csv", "clean.csv"])
    events=json.loads((p/'relations.json').read_text(encoding='utf8'))
    verify_qc(log,cfg,events)
    require(q['relation_checks']==Counter(e['status'] for e in events),'relation counts')
    require(len(raw) == len(log) == len({r["source"] for r in log}), "input coverage")
    groups = defaultdict(list)
    metrics = defaultdict(list)
    for k in rules:
        metrics[k] = []
    for original, r in zip(raw, log):
        loc = r["source"]
        require(all(r[k] == v for k, v in original.items()), loc)
        metrics[r["metric"]].append(r)
        if r["key"].strip():
            groups[r["key"], r["metric"]].append(r)
        if r["qc"] != "ok":
            require(r["action"] == "hold", loc)
        else:
            require(r["key"].strip() and r["candidate"] != "", loc)
        if r["action"] != "keep":
            require(r["clean"] == "", loc)
        if r["candidate"] == "":
            require(r["action"] == "hold", loc)
            continue
        m = rules[r["metric"]]
        [(a, b)] = [pair for u, pair in m["units"].items() if norm(u) == norm(r["parsed_unit"])]
        text = r["parsed_value"].strip().replace("−", "-")
        if m.get("decimal") == ",":
            text = text.replace(",", ".")
        value = F(r["candidate"])
        require((value - F(b)) / F(a) == F(text) == F(r["normalized"]), loc)
        require(
            F(a) == F(r["scale"]) and F(b) == F(r["offset"]) and r["target"] == m["target"], loc
        )
        if r["qc"] == "ok":
            require(r["value"].strip() not in m.get("codes", {}), loc)
            if "min" in m:
                require(
                    value > F(m["min"]) or (not m.get("open_min") and value == F(m["min"])), loc
                )
            if "max" in m:
                require(
                    value < F(m["max"]) or (not m.get("open_max") and value == F(m["max"])), loc
                )
            if m.get("integer"):
                require(value.denominator == 1, loc)
            if "allowed" in m:
                require(value in map(F, m["allowed"]), loc)
    for k, group in groups.items():
        valid = [r for r in group if r["qc"] == "ok"]
        values = {F(r["candidate"]) for r in valid}
        for i, r in enumerate(valid):
            expected = "conflict" if len(values) > 1 else ("duplicate" if i else "keep")
            require(r["action"] == expected, k)
            if expected == "duplicate":
                require(r["link"] == valid[0]["source"], k)
            if expected == "keep":
                require(r["clean"] == r["candidate"], k)
    expected = [
        {k: r[k] for k in ["source", "key", "metric", "clean", "target"]}
        for r in log
        if r["action"] == "keep"
    ]
    require(expected == clean, "clean projection")
    require(set(metrics) == set(q["by_metric"]), "metric set")
    require(
        q["duplicate_key_groups"] == sum(len(g) > 1 for g in groups.values()), "duplicate groups"
    )
    for stats, rows in [(q, log)] + [(q["by_metric"][k], v) for k, v in metrics.items()]:
        require(
            len(rows) == stats["n"] and Counter(r["action"] for r in rows) == stats["actions"],
            "actions",
        )
        issues = Counter(code for r in rows for code in r["qc"].split("|") if code != "ok")
        require(issues == stats["issues"], "issue counts")
        blanks = sum(not r["value"].strip() for r in rows)
        require(
            blanks == stats["raw_blank"]
            and stats["raw_blank_rate"] == (blanks / len(rows) if rows else None),
            "blanks",
        )
        kept = [r for r in rows if r["action"] == "keep"]
        require(stats['usable']==len(kept) and
                stats['explicitly_repaired']==sum(bool(json.loads(r['repairs'])) for r in kept),'usable and repaired')
        loss=sum(not r['value'].strip() or any(label in r['qc'].split('|') for label in
                 rules.get(r['metric'],{}).get('missing_labels',['missing'])) for r in rows)
        require(loss==stats['missing'] and stats['missing_rate']==(loss/len(rows) if rows else None),'missing rate')
        require(
            sum(F(r["scale"]) != 1 or F(r["offset"]) != 0 for r in kept) == stats["converted_kept"],
            "units",
        )
        require(
            sum(r["value"] != r["clean"] or r["unit"] != r["target"] for r in kept)
            == stats["changed_kept"],
            "edits",
        )
        require(
            len({(r["key"], r["metric"]) for r in rows if r["action"] == "conflict"})
            == stats["conflicts"],
            "conflicts",
        )
    print("Verified:", len(raw), "source cells,", len(clean), "kept,", len(metrics), "metrics")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
