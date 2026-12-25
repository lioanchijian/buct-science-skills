"""Read-only verification. Fraction arithmetic is independent of the Decimal cleaning path."""
import csv, io, json, sys, hashlib, re
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path
import unicodedata
from storage import repair, code_spelling, decode_text, representative, uncertainty_parts, repair_half

def factor(x):
    return F(str(x).strip().replace('−','-'))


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
    if not m:
        require(not any(r[k] for k in ("rule_ref","repair_ref","target","normalized","scale","offset","steps","limit_op","limit_value"))
                and r['repairs']=='[]' and r['parsed_value']==r['value'].strip() and r['parsed_unit']==r['unit'].strip(),
                r['source']+' unknown metric')
        return ['unknown_metric'],None
    text,u,trace,blocked=repair(r['value'],r['unit'],m)
    uncertainty=dict(m,codes=m.get('half_codes',m.get('codes',{})))
    half_text,half_blocked=repair_half(r,m.get('half_unit',u),uncertainty,trace)
    require((text,u,trace)==(r['parsed_value'],r['parsed_unit'],json.loads(r['repairs'])),r['source']+' operation log')
    # Traverse in reverse, checking that every stored intermediate spelling is connected.
    recovered={"unit":u,"value":text}
    if r.get('half_column'):recovered['half_value']=half_text
    for step in reversed(trace):
        field=step["field"]
        require(recovered[field]==step["after"],r["source"]+" disconnected correction")
        recovered[field]=step["before"]
    require(all(recovered[k]==r[k].strip() for k in recovered),r["source"]+" irrecoverable raw value")
    require(r['rule_ref']==m.get('ref','metrics/'+r['metric']),r['source']+' rule')
    require(r['repair_ref']==(m.get('repair',{}).get('ref','') if trace else ''),r['source']+' evidence')
    require(r['target']==m['target'],r['source']+' target')
    factors={norm(k):pair for k,pair in m['units'].items()}
    flags=[] if norm(u) in factors else ['unknown_unit']
    threshold=None
    canonical=None
    half_val=None
    if blocked: flags.append(blocked)
    elif text in m.get('codes',{}): flags.append(m['codes'][text])
    elif not text: flags.append('missing')
    elif text.startswith(('<','>','≤','≥')):
        flags.append('censored')
        op=next(k for k in ('>=','<=','>','<','≥','≤') if text.startswith(k))
        token=text[len(op):].strip()
        try:
            limit=frac(token,m)
            if token in m.get("codes",{}): raise ValueError
            if m.get("numeric_codes"):
                for s in m.get("codes",{}):
                    try: code=frac(code_spelling(s,m),m)
                    except ValueError: continue
                    if code==limit: raise ValueError
        except ValueError: flags.append("invalid_limit")
        else:
            if norm(u) in factors:
                scale,offset=map(factor,factors[norm(u)])
                sign=op[0] in ('>','≥')
                if scale<0: sign=not sign
                expected=('>' if sign else '<')+('=' if op in ('<=','>=','≤','≥') else '')
                threshold=expected,scale*limit+offset
    else:
        split=uncertainty_parts(text,m)
        if split=="invalid": flags.append('parse_error')
        elif split and split[0] in m.get('codes',{}): flags.append(m['codes'][split[0]])
        elif split and split[1] in m.get('codes',{}): flags.append('missing_half')
        else:
            try:
                val=frac(split[0] if split else text,m)
                if split:
                    half_val=frac(split[1],m)
            except ValueError: flags.append('parse_error')
            else:
                codes_by_value={}
                if m.get('numeric_codes'):
                    for k,reason in m.get('codes',{}).items():
                        try: code=frac(code_spelling(k,m),m)
                        except ValueError: continue
                        codes_by_value[code]=reason
                reason_code=codes_by_value.get(val)
                if split and reason_code: flags.append(reason_code)
                elif split and half_val in codes_by_value: flags.append('missing_half')
                elif split and half_val<0: flags.append('parse_error')
                elif split and m['plusminus']=='hold':
                    flags.append('uncertainty')
                else:
                    canonical=val
                    if reason_code: flags.append(reason_code)
    if r.get('half_column') and not flags:
        require(m.get('plusminus') in ('center','hold') and r['half_kind'].strip() and r['half_ref'].strip(),
                r['source']+' uncertainty policy')
        if half_val is not None: flags.append('ambiguous_half')
        elif half_blocked:flags.append('invalid_half')
        elif not half_text or half_text in uncertainty.get('codes',{}): flags.append('missing_half')
        else:
            try: half_val=frac(half_text,m)
            except ValueError: flags.append('invalid_half')
            else:
                sentinels=set()
                if m.get('numeric_codes'):
                    for code in uncertainty.get('codes',{}):
                        try: sentinels.add(frac(code_spelling(code,m),m))
                        except ValueError: continue
                if half_val in sentinels: flags.append('missing_half')
                elif half_val<0: flags.append('invalid_half')
                elif m['plusminus']=='hold': flags.append('uncertainty')
    got=None if not r["limit_op"] and not r["limit_value"] else (r["limit_op"],F(r["limit_value"]))
    require(got==threshold,r["source"]+" threshold")
    require((not r['normalized'] and canonical is None) or (r['normalized'] and F(r['normalized'])==canonical),
            r["source"]+" normalized")
    if flags:
        require(not any(r[k] for k in ["scale","offset","steps"]),r["source"]+" unexpected conversion")
        require(r['uncertainty_half']=='',r["source"]+" unexpected uncertainty half")
        return flags,None
    a,b=factors[norm(u)]
    v=val*factor(a)+factor(b)
    expected_steps=[('trim',r['value']!=r['value'].strip()),('minus','−' in text),
                    ('decimal_comma',',' in text),('exponent','e' in text.lower()),
                    ('uncertainty',half_val is not None),
                    ('unit_normalize',u!=norm(u) or r['unit']!=r['unit'].strip()),
                    ('unit_map',norm(u)!=norm(m['target'])),('affine',(factor(a),factor(b))!=(1,0))]
    require(r["steps"]=="|".join(k for k,yes in expected_steps if yes),r['source']+' steps')
    if half_val is not None:
        hu=norm(m['half_unit']) if r.get('half_column') and 'half_unit' in m else norm(u)
        require(r['uncertainty_half'] and F(r['uncertainty_half'])==abs(factor(factors[hu][0]))*half_val,r['source']+' uncertainty half')
    else:
        require(r['uncertainty_half']=='',r['source']+' uncertainty half')
    if 'min' in m and (v<factor(m['min']) or (v==factor(m['min']) and m.get('open_min'))):flags.append('below_min')
    if 'max' in m and (v>factor(m['max']) or (v==factor(m['max']) and m.get('open_max'))):flags.append('above_max')
    if 'allowed' in m and v not in map(factor,m['allowed']): flags.append('domain')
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
        for (table,_),row in index.items():
            if spec.get("table",table)!=table: continue
            hold=spec.get("hold","both")
            a,b=row[spec['left']],row[spec['right']]
            (fa,x),(fb,y)=decisions[a],decisions[b]
            state='unavailable'
            if not fa and not fb:
                cmp=(x>y)-(x<y)
                state='pass' if cmp in {'<=':(-1,0),'<':(-1,),'==':(0,),'>=':(0,1),'>':(1,)}[spec['op']] else 'fail'
                if state=='fail':
                    for loc in {"left":[a],"right":[b],"both":[a,b]}[hold]:
                        holds[loc].append('relation:'+spec['id'])
            expected.append(dict(rule=spec['id'],ref=spec['ref'],left=a,right=b,op=spec['op'],status=state,hold=hold))
    require(events==expected,'cross-column checks')
    for r in log:
        loc=r['source']
        flags,v=decisions[loc]
        require(r['qc']==('|'.join(flags+holds[loc]) or 'ok'),loc+' qc')
        require((v is None and r['candidate']=='') or (v is not None and F(r['candidate'])==v),loc+' candidate')


def verify(p,src=None,rules=None):
    if src is not None or rules is not None:
        require(src is not None and rules is not None,'supply both source and rules')
        require(Path(src).read_bytes()==(p/'source.snapshot').read_bytes(),'external source differs')
        require(Path(rules).read_bytes()==(p/'audit/rules.json').read_bytes(),'external rules differ')
    if (p/'manifest.json').exists() and (p/'audit').is_dir():
        from review import check_batch
        verify(p/'audit')
        check_batch(p)
        return
    def load(name):
        if name == "cells.csv":
            text, used = decode_text(p / name)
            return list(csv.DictReader(io.StringIO(text, newline=""), strict=True))
        with (p / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, strict=True))

    from audit import unique, nonfinite, validate
    q = json.loads((p / "quality.json").read_text(encoding="utf8"),object_pairs_hook=unique,parse_constant=nonfinite)
    for filename in ["cells.csv", "rules.json", "audit.py","storage.py","verify.py",
                     "ledger.csv", "clean.csv","relations.json"]:
        require(
            hashlib.sha256((p / filename).read_bytes()).hexdigest() == q["sha256"][filename],
            filename,
        )
    cfg=json.loads((p/"rules.json").read_text(encoding="utf-8-sig"),parse_float=str,
                   object_pairs_hook=unique,parse_constant=nonfinite)
    rules=cfg["metrics"]
    validate(rules)
    raw, log, clean = map(load, ["cells.csv", "ledger.csv", "clean.csv"])
    events=json.loads((p/'relations.json').read_text(encoding='utf8'))
    verify_qc(log,cfg,events)
    require(q['relation_checks']==Counter(e['status'] for e in events),'relation counts')
    require(len(raw) == len(log) == len({r["source"] for r in log}), "input coverage")
    require(q['empty']==(not raw) and q['engine']=='2.6','version or empty status')
    require(q['source_encoding']==decode_text(p/'cells.csv')[1],'source encoding')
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
        else:
            require(not r["link"],loc+" no key link")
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
        spelling = r["parsed_value"].strip().replace("−", "-")
        split_u = uncertainty_parts(spelling, m)
        text = (split_u[0] if split_u not in (None, "invalid") else spelling)
        if m.get("decimal") == ",":
            text = text.replace(",", ".")
        value = F(r["candidate"])
        require((value - factor(b)) / factor(a) == F(text) == F(r["normalized"]), loc)
        require(
            factor(a) == F(r["scale"]) and factor(b) == F(r["offset"]) and r["target"] == m["target"], loc
        )
        if r["qc"] == "ok":
            require(r["value"].strip() not in m.get("codes", {}), loc)
            if "min" in m:
                require(
                    value > factor(m["min"]) or (not m.get("open_min") and value == factor(m["min"])), loc
                )
            if "max" in m:
                require(
                    value < factor(m["max"]) or (not m.get("open_max") and value == factor(m["max"])), loc
                )
            if m.get("integer"):
                require(value.denominator == 1, loc)
            if "allowed" in m:
                require(value in map(factor, m["allowed"]), loc)
    for k, group in groups.items():
        valid = [r for r in group if r["qc"] == "ok"]
        values = {(F(r["candidate"]),F(r["uncertainty_half"]) if r["uncertainty_half"] else None,
                   r.get("half_kind","")) for r in valid}
        rep = min(valid, key=representative) if valid and len(values) <= 1 else None
        anchor = min(valid or group, key=representative)["source"]
        for r in group:
            link=(rep["source"] if r["action"]=="duplicate" else anchor) if len(group)>1 else ""
            require(r["link"]==link,r["source"]+" group link")
        for r in valid:
            expected = "conflict" if len(values) > 1 else ("keep" if r is rep else "duplicate")
            require(r["action"] == expected, k)
            if expected == "duplicate":
                require(r["link"] == rep["source"], k)
            if expected == "keep":
                require(r["clean"] == r["candidate"], k)
    clean_keys=["source","key","metric","clean","target"]
    if any("half_column" in r or r["uncertainty_half"] for r in log):
        clean_keys.append("uncertainty_half")
    if any("half_column" in r for r in log):
        clean_keys+=["half_kind","half_ref"]
    expected = [
        {k: r[k] for k in clean_keys}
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
        require(stats["uncertainty_kept"]==sum(bool(r["uncertainty_half"]) for r in kept)
                and stats["uncertainty_missing"]==issues.get("missing_half",0),'uncertainty counts')
        require(stats["quantified_limits"]==sum(bool(r['limit_value']) for r in rows),'quantified limits')
        require(stats["duplicate_groups"]==len({(r["key"],r["metric"]) for r in rows if r["action"]=="duplicate"}),
                'duplicate groups with a representative')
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
    if len(sys.argv) not in (2,4):raise SystemExit('verify.py RUN [SOURCE RULES]')
    verify(*map(Path,sys.argv[1:]))
    print('Originals verified' if len(sys.argv)==4 else 'Snapshot only')
