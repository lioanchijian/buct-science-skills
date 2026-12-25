"""Build and recheck record-level deliverables against the original table snapshot."""
import csv
import json
from pathlib import Path
from collections import Counter, defaultdict
from audit import digest, unique, nonfinite, config_json
from verify import require

FILES = [
    "source.snapshot","cells.csv","lineage.jsonl","table.py","audit.py","verify.py","review.py","storage.py",
    "audit/quality.json","audit/rules.json","audit/cells.csv","audit/ledger.csv","audit/clean.csv",
    "audit/relations.json","records.csv","changes.csv","quality.md",
]
COLUMNS = ["metric","clean","target","action","qc","limit_op","limit_value","uncertainty_half"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=unique,parse_constant=nonfinite)


def rows(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f, strict=True)
        fields=reader.fieldnames
        require(fields and len(fields)==len(set(fields)),path.name+" header")
        data=list(reader)
        require(all(None not in r and None not in r.values() for r in data),path.name+" shape")
        return fields,data


def save(path,fields,data):
    with path.open("w",encoding="utf8",newline="") as f:
        wr=csv.DictWriter(f,fields)
        wr.writeheader()
        wr.writerows(data)


def json_line(v): return json.dumps(v,ensure_ascii=False,separators=(",",":"))


def links(folder):
    with (folder/"lineage.jsonl").open(encoding="utf8") as f:
        return [json.loads(s, object_pairs_hook=unique,parse_constant=nonfinite) for s in f]


def wide_fields(layout):
    return ["record","row_id","raw_key","key"] + [
        m["value"]+"__"+kind for m in layout["measurements"] for kind in COLUMNS
    ]


def changed(r):
    return (r["action"]!="keep" or r["repairs"]!="[]" or
            (r["unit"],r["value"])!=(r["target"],r["clean"]))


def record_summary(outrows,layout):
    cols=[m["value"]+"__action" for m in layout["measurements"]]
    kept=[sum(r[c]=="keep" for c in cols) for r in outrows]
    return dict(records_with_kept=sum(k>0 for k in kept),records_complete=sum(k==len(cols) for k in kept),
                records_without_kept=kept.count(0),unique_nonblank_keys=len({r['key'] for r in outrows if r['key']}),
                records_without_key=sum(not r['key'] for r in outrows),
                records_with_key_alias=sum(bool(r["key"]) and r["key"]!=r["raw_key"] for r in outrows))


def readable(value):
    return str(value).replace("|","\\|").replace("\r"," ").replace("\n"," ").replace("<","&lt;").replace(">","&gt;")


def report_text(q,manifest,ledger):
    a=Counter(q["actions"])
    lines=["# 逐格清洗复核报告","",
           f"来源为 {readable(manifest['source_file'])}，共 {manifest['records']} 条原记录，"
           f"{manifest['unique_nonblank_keys']} 个不同的非空业务键。"
           f"{manifest['records_with_key_alias']} 条记录使用了明确指定的别名，{manifest['records_without_key']} 条缺少完整业务键。","",
           f"原表 {q['n']} 格中保留 {a['keep']} 格，合并重复 {a['duplicate']} 格，"
           f"隔离 {a['hold']} 格，同键冲突 {a['conflict']} 格。"
           f"{manifest['records_with_kept']} 行至少保留一格，{manifest['records_complete']} 行的测量格全部保留。","",
           "## 各指标与有效分母","",
           f"保留值中有 {q['uncertainty_kept']} 格带可用半宽（包括零）。"
           f"另有 {q['uncertainty_missing']} 格标记为半宽缺报。分列误差是该测量的附属字段，不另计样本。","",
           "| 指标 | 总格数 | 原始空白 | 按字典缺失 | 缺失率 | 保留 | 合并重复 | 隔离 | 冲突 | 修复后保留 | 换算后保留 | 有阈值的删失 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for key,m in q["by_metric"].items():
        counts=Counter(m["actions"])
        rate="未定义" if not m["n"] else format(m["missing_rate"],".2%")
        vals=[key,m["n"],m["raw_blank"],m["missing"],rate,counts["keep"],counts["duplicate"],counts["hold"],
              counts["conflict"],m["explicitly_repaired"],m["converted_kept"],m["quantified_limits"]]
        lines.append("| "+" | ".join(map(readable,vals))+" |")
    lines+=["","缺失率以该指标的全部源格为分母。原始空白包含在缺失数中。修复、换算、问题类别可以重叠，四种处理动作互斥。","",
            "## 异常与修复定位","","| 类别 | 涉及格数 | 一个源格 |","|---|---:|---|"]
    examples=defaultdict(list)
    for r in ledger:
        for reason in set(r["qc"].split("|"))-{"ok"}: examples[reason].append(r["source"])
        if r["action"] in ("conflict","duplicate"): examples[r["action"]].append(r["source"])
        if r["action"]=="keep" and changed(r): examples["changed / "+r["metric"]].append(r["source"])
    if not examples: lines.append("| 无 | 0 | — |")
    for label,locations in sorted(examples.items()):
        lines.append(f"| {readable(label)} | {len(locations)} | {readable(locations[0])} |")
    if q["relation_checks"]:
        rel=Counter(q["relation_checks"])
        lines+=["",f"跨列比较通过 {rel['pass']} 次，违例 {rel['fail']} 次，"
                f"缺少可比值 {rel['unavailable']} 次。证据在 audit/relations.json。"]
    lines+=["","## 使用边界","",
            "records.csv 按原序保留所有行。每列的 clean 只含保留值。按业务键比较时检查来源和单位，"
            "不同指标可能有不同的可用行。禁止把不同记录的格子拼成一条实测记录。",
            "changes.csv 列出改写或未被保留的格子。完整原值、理由与代表格见 audit/ledger.csv。"
            "删失界限单列保存。uncertainty_half 使用目标单位，只有 keep 行可与 clean 配对使用。"
            "空白半宽表示未提供或未换算，不能视为零。未填补缺失，不能用汇总表还原个体分布。",
            "使用前对照原始工单与数据字典复核规则、未决冲突和覆盖范围。",""]
    return "\n".join(lines)


def originals(layout,recs):
    keep=layout.get('preserve_columns',False)
    if keep is False:return {}
    fields=list(dict.fromkeys(k for r in recs for k in r))
    if isinstance(keep,list):
        require(len(keep)==len(set(keep)) and set(keep)<=set(fields),'requested original columns')
        fields=keep
    else:require(keep is True,'preserve_columns must be true or a field list')
    used=set(wide_fields(layout))
    names={}
    for k in fields:
        label=k
        while label in used:label='raw__'+label
        names[k]=label;used.add(label)
    return names


def export_batch(folder,m,cfg):
    layout=cfg["layout"]
    lineage=links(folder)
    headers,log=rows(folder/"audit/ledger.csv")
    require(len(lineage)==len(log),"lineage size")
    wide={}
    for l,r in zip(lineage,log):
        key=l["record"]
        item=wide.setdefault(key,dict(record=str(key),row_id=l["row_id"] or "",
                                       raw_key=json_line(l["raw_key"]),key=r["key"]))
        for suffix in COLUMNS: item[l["column"]+"__"+suffix]=r[suffix]
    out=list(wide.values())
    from table import records,scalar
    recs=list(records(folder/'source.snapshot',layout)) if layout.get('preserve_columns') else []
    raw=originals(layout,recs)
    if raw:
        require(len(recs)==len(out),'raw count')
        for row,rec in zip(out,recs):
            row.update({label:scalar(rec.get(k)) for k,label in raw.items()})
        m['raw_columns']=raw
    save(folder/"records.csv",list(raw.values())+wide_fields(layout),out)
    save(folder/"changes.csv",headers,[r for r in log if changed(r)])
    m.update(record_summary(out,layout))
    q=read(folder/"audit/quality.json")
    (folder/"quality.md").write_bytes(report_text(q,m,log).encode("utf8"))
    m["files"]={name:digest(folder/name) for name in FILES}


def check_batch(folder):
    """Revisit every source row, including held cells and rows with incomplete keys."""
    from table import records, scalar
    folder=Path(folder)
    m=read(folder/"manifest.json")
    cfg=config_json(folder/"audit/rules.json")
    layout=cfg["layout"]
    require(m["table"]==layout.get("table",m["source_file"]),"source table")
    require(set(m["files"])==set(FILES),"batch file list")
    for name,expected in m["files"].items():
        require(digest(folder/name)==expected,name)
    require(m["sha256"]==m["files"]["source.snapshot"] and m["lineage_sha256"]==m["files"]["lineage.jsonl"],
            "snapshot or lineage hash")
    require(m["files"]["cells.csv"]==m["files"]["audit/cells.csv"],"expanded cells differ")
    headers,log=rows(folder/"audit/ledger.csv")
    lineage=links(folder)
    columns,wide=rows(folder/"records.csv")
    rawcols=originals(layout,list(records(folder/'source.snapshot',layout)) if layout.get('preserve_columns') else [])
    require(m.get('raw_columns',{})==rawcols and columns==list(rawcols.values())+wide_fields(layout),'wide columns')
    pos=0
    count=0
    for count,rec in enumerate(records(folder/"source.snapshot",layout),1):
        require(count<=len(wide),"missing row")
        item=wide[count-1]
        require(all(item[name]==scalar(rec.get(k)) for k,name in rawcols.items()),'unmapped input column changed')
        raw=[scalar(rec[k]) for k in layout["keys"]]
        keyparts=[layout.get("aliases",{}).get(k,{}).get(x,x) for k,x in zip(layout["keys"],raw)]
        key=json_line(keyparts) if all(x.strip() for x in raw+keyparts) else ""
        identity=rec.get(layout["id"]) if "id" in layout else None
        require((item["record"],item["row_id"],item["raw_key"],item["key"])==
                (str(count),identity or "",json_line(raw),key),"record "+str(count))
        for spec in layout["measurements"]:
            col=spec["value"]
            require(pos<len(log) and pos<len(lineage),"missing ledger or lineage entry")
            r,link=log[pos],lineage[pos]
            require(r.get('source_id','')==(identity or ''),'source identity differs from original table')
            loc=json_line([m["table"],count,col])
            expected_link=dict(source=loc,raw_key=raw,key=key,null=rec[col] is None,row_id=identity,
                               column=col,record=count,key_changed=raw!=keyparts)
            if layout.get('format')=='sqlite':
                expected_link['sqlite']=rec.provenance
            if "half_column" in spec:
                half=spec["half_column"]
                expected_link.update(half_column=half,half_value=scalar(rec[half]),half_null=rec[half] is None,
                                     half_kind=spec["half_kind"],half_ref=spec["half_ref"])
                require(all(r[k]==expected_link[k] for k in ('half_column','half_value','half_kind','half_ref')),
                        loc+" separate uncertainty")
            else:
                require(not any(r.get(k) for k in ('half_column','half_value','half_kind','half_ref')),loc+" unexpected uncertainty")
            require(link==expected_link,loc+" provenance")
            metric=spec["metric"] if "metric" in spec else scalar(rec[spec["metric_column"]])
            unit=spec["unit"] if "unit" in spec else scalar(rec[spec["unit_column"]])
            require((r["source"],r["key"],r["metric"],r["unit"],r["value"])==
                    (loc,key,metric,unit,scalar(rec[col])),loc+" raw mapping")
            require(all(item[col+"__"+s]==r[s] for s in COLUMNS),loc+" projected value")
            pos+=1
    require(pos==len(log)==len(lineage)==m["expected_cells"] and count==len(wide)==m["records"],"record count")
    require(all(m[k]==v for k,v in record_summary(wide,layout).items()),"record summary")
    require(rows(folder/"changes.csv")== (headers,[r for r in log if changed(r)]),"change list")
    require((folder/"quality.md").read_bytes()==report_text(read(folder/"audit/quality.json"),m,log).encode("utf8"),
            "readable quality report")
    print("Verified original rows, lineage, record projection and report:",count,"records")
