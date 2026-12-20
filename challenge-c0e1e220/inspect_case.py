"""Read-only inventory and final contract checks. Standard library only."""
import argparse, collections, csv, hashlib, json, sqlite3
from pathlib import Path
from contextlib import closing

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

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument("root",type=Path,nargs="?",default="/input")
    a.add_argument("--check",type=Path)
    args=a.parse_args()
    if args.check: verify(args.root,args.check)
    else: inventory(args.root)
