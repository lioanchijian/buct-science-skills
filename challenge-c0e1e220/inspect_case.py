"""Read-only inventory and final contract checks. Standard library only."""
import argparse, collections, csv, hashlib, json, sqlite3
from pathlib import Path
from contextlib import closing
from decimal import Decimal,InvalidOperation
import os

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def quote(s):
    return '"' + s.replace('"', '""') + '"'

def db(p):
    c = sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)
    c.execute("pragma query_only=1")
    c.execute("pragma trusted_schema=off")
    return c

def tables(c):
    return [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]

def inventory(root):
    for p in sorted(root.rglob("*")):
        if not p.is_file(): continue
        print(p.relative_to(root),p.stat().st_size,sha(p))
        try:
            if p.suffix.lower() in ('.sqlite','.sqlite3','.db','.db3'):
                with closing(db(p)) as c:
                    for t in tables(c):
                        print(t,c.execute("SELECT count(*) FROM "+quote(t)).fetchone()[0],
                              c.execute('PRAGMA table_info('+quote(t)+')').fetchall())
            elif p.suffix.lower() in ('.csv','.tsv'):
                with p.open(encoding='utf-8-sig',newline='') as f:
                    r=csv.reader(f,delimiter='\t' if p.suffix.lower()=='.tsv' else ',')
                    print(next(r),sum(1 for _ in r),'logical records')
            elif p.name=='case.json':
                x=json.loads(p.read_text(encoding='utf-8-sig'))
                print(list(x),x.get('case_id'),json.dumps(x.get('output_contract'),ensure_ascii=False))
        except Exception as e: print("INSPECTION FAILED",str(e))

def required(c):
    if isinstance(c,list):
        return [k if isinstance(k,str) else k.get("name",k.get("field")) for k in c if isinstance(k,(dict,str))]
    if isinstance(c,dict):
        for key in ['required_fields','required','fields','properties']:
            if key in c and isinstance(c[key],(list,dict)): return required(c[key])
        return list(c)
    return []

def verify(root,out):
    case=json.loads((root/'case.json').read_text(encoding='utf-8-sig'))
    result=json.loads((out/'result.json').read_text(encoding="utf-8-sig"),
                      parse_constant=lambda v: (_ for _ in ()).throw(ValueError(v)))
    assert case['case_id']==result['case_id'], 'case_id mismatch'
    keys=required(case['output_contract'])
    print('Check inferred keys manually against original schema:',keys)
    print('Missing or null:',[k for k in keys if k not in result or result[k] is None])
    for f in out.rglob("manifest.json"):
        files=json.loads(f.read_text(encoding="utf8"))
        assert all(sha(f.parent/k)==v for k,v in files.items()),f
        print("Verified",len(files),"files in",f.parent)
    print("Strict JSON parsed. Check nested fields, evidence, units and substantive requirements manually.")

def starter(path,dest,table=None,case=None):
    """Sample field types without assigning study roles, units or a scientific question."""
    if table:
        with closing(db(path)) as con:
            if table not in tables(con):raise ValueError('Choose a named table from inventory')
            cursor=con.execute('SELECT * FROM '+quote(table)+' LIMIT 2048')
            columns=[d[0] for d in cursor.description]
            rows=cursor.fetchall()
    else:
        import itertools
        if path.suffix.lower() not in ('.csv','.tsv'):raise ValueError('For a database specify --table')
        with path.open(encoding='utf-8-sig',newline='') as f:
            reader=csv.reader(f,delimiter='\t' if path.suffix.lower()=='.tsv' else ',',strict=True)
            columns=next(reader)
            rows=list(itertools.islice(reader,2048))
    if (not rows or not columns or not all(columns) or len(columns)!=len(set(columns)) or
        any(len(r)!=len(columns) for r in rows)):
        raise ValueError('Check header, row width or missing data')
    fields={}
    for col,values in zip(columns,zip(*rows)):
        tokens={str(x).strip() for x in values if x is not None and str(x).strip()}
        try:
            nums=[Decimal(v) for v in tokens]
            numeric=bool(nums) and all(v.is_finite() for v in nums)
        except InvalidOperation:numeric=False
        leading=any(len(t)>1 and t[0]=='0' and t.isdigit() for t in tokens)
        if leading:spec=dict(type='text',review='preserve leading zeros, verify ID or code')
        elif numeric and len(tokens)<=10 and all(x==x.to_integral_value() for x in nums):
            spec=dict(type='category',levels=sorted(tokens),review='possible code or discrete measurement, verify')
        elif numeric:spec=dict(type='number',unit='?',review='confirm units and scale')
        else:spec=dict(type='text',review='verify category, missing codes and numeric formatting')
        fields[col]=spec
    source=dict(path=os.path.relpath(path.resolve(),dest.parent.resolve()).replace(os.sep,'/'))
    if table:source['table']=table
    if not table and path.suffix.lower()=='.tsv':source['delimiter']='\t'
    case_id=json.loads(case.read_text(encoding='utf-8-sig'))['case_id'] if case else None
    data=dict(case_id=case_id,source=source,fields=fields,missing=[''],key=[],duplicates='keep',jobs=[],
              design='',evidence='',review_required=True,inspected_rows=len(rows))
    with dest.open('x',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
    print('Review draft only. Verify fields, design, evidence, duplicate policy, missing codes and jobs.')


if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument("root",type=Path,nargs="?",default="/input")
    a.add_argument("--check",type=Path)
    a.add_argument('--init',type=Path,help='New draft plan from one CSV, TSV or SQLite table')
    a.add_argument('--case',type=Path,help='Copy the original case_id only')
    a.add_argument('--table',help='SQLite source table for --init')
    args=a.parse_args()
    if args.init:starter(args.root,args.init,args.table,args.case)
    elif args.check: verify(args.root,args.check)
    else: inventory(args.root)
