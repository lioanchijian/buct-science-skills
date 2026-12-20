"""Check a real case, the proposed result and the files named on the command line."""
import json, math, os, re, sys, tempfile, zipfile
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree as ET


def require(ok, why):
    if not ok: raise ValueError(why)


def distinct(items):
    obj=dict(items)
    require(len(obj)==len(items),'duplicate JSON key')
    return obj


def finite(s):
    x=float(s)
    require(math.isfinite(x),'non-finite number')
    return x


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),object_pairs_hook=distinct,
                      parse_float=finite,parse_constant=finite)


def check_file(root,name):
    require(isinstance(name,str) and name and not Path(name).is_absolute() and
            not PureWindowsPath(name).anchor and ".." not in PureWindowsPath(name).parts,
            'use output-relative filenames')
    p=(root/name).resolve(strict=True)
    require(root in p.parents and p.is_file() and p.stat().st_size and p!=root/'result.json',
            'invalid or empty artifact '+name)
    ext=p.suffix.lower()
    if ext=='.json': read(p)
    if ext in ('.pptx','.xlsx','.docx'):
        main={'.pptx':'ppt/presentation.xml','.xlsx':'xl/workbook.xml','.docx':'word/document.xml'}
        with zipfile.ZipFile(p) as z:
            require(z.testzip() is None and main[ext] in z.namelist(),'damaged Office file')
            ET.fromstring(z.read(main[ext]))
    elif ext=='.svg':
        require(ET.parse(p).getroot().tag.split('}')[-1]=='svg','wrong SVG root')
    elif ext=='.pdf':
        with p.open('rb') as f:
            require(f.read(5)==b'%PDF-','wrong PDF signature')
            f.seek(max(0,p.stat().st_size-2048))
            require(b'%%EOF' in f.read(),'truncated PDF')
    elif ext=='.png':
        with p.open('rb') as f:
            require(f.read(8)==b'\x89PNG\r\n\x1a\n','wrong PNG signature')
            f.seek(-12,2)
            require(f.read()[4:8]==b'IEND','truncated PNG')
    return p


def required_fields(obj):
    if isinstance(obj,list):
        for item in obj:
            if isinstance(item,str): yield item
            if isinstance(item,dict) and item.get('required',True):
                name=item.get('name',item.get('field',item.get('key')))
                if name: yield name
    if isinstance(obj,dict):
        for key in ('required','required_fields','required_keys','fields'):
            if isinstance(obj.get(key),list): yield from required_fields(obj[key])
        fields=obj.get('properties',obj.get('fields',obj))
        if isinstance(fields,dict):
            for k,v in fields.items():
                if isinstance(v,dict) and v.get('required') is True: yield k


def same(x,y):
    if type(x) is bool or type(y) is bool: return x is y
    if isinstance(x,dict) and isinstance(y,dict):
        return x.keys()==y.keys() and all(same(x[k],y[k]) for k in x)
    if isinstance(x,list) and isinstance(y,list):
        return len(x)==len(y) and all(same(a,b) for a,b in zip(x,y))
    return x==y


def typed(v,rule,loc,files):
    if not isinstance(rule,dict): return
    kind=rule.get('type')
    types=kind if isinstance(kind,list) else [kind]
    actual={str:'string',list:'array',dict:'object',bool:'boolean',int:'integer',
            float:'number',type(None):'null'}[type(v)]
    allowed={'string','array','object','boolean','integer','number','null','path'}
    if kind and all(t in allowed for t in types):
        require(actual in types or (actual=='integer' and 'number' in types) or
                (actual=='string' and 'path' in types) or (v is None and rule.get('nullable')),
                loc+' has wrong type')
    if 'const' in rule: require(same(v,rule['const']),loc+' differs from const')
    if 'value' in rule and (kind or rule.get('required') is True):
        require(same(v,rule['value']),loc+' differs from required value')
    if isinstance(rule.get('enum'),list): require(any(same(v,t) for t in rule['enum']),loc+' outside enum')
    if 'path' in types and v is not None: require(v in files,loc+' unverified file')
    if type(v) in (float,int):
        if 'minimum' in rule: require(v>=rule['minimum'],loc+' below minimum')
        if 'maximum' in rule: require(v<=rule['maximum'],loc+' above maximum')
        if type(rule.get('exclusiveMinimum')) in (float,int):
            require(v>rule['exclusiveMinimum'],loc+' below exclusive minimum')
        if type(rule.get('exclusiveMaximum')) in (float,int):
            require(v<rule['exclusiveMaximum'],loc+' above exclusive maximum')
    if isinstance(v,(list,dict,str)):
        units={list:'Items',dict:'Properties',str:'Length'}[type(v)]
        require(len(v)>=rule.get('min'+units,0) and len(v)<=rule.get('max'+units,len(v)),
                loc+' wrong size')
    if isinstance(v,str) and isinstance(rule.get('pattern'),str):
        require(re.search(rule['pattern'],v) is not None,loc+' fails pattern')
    if isinstance(v,dict):
        missing=set(required_fields(rule))-set(v)
        require(not missing,loc+' missing fields '+str(sorted(missing)))
        specs=rule.get('properties',rule.get('fields',rule))
        if isinstance(specs,list):
            specs={r.get('name',r.get('field',r.get('key'))):r for r in specs if isinstance(r,dict)}
        if isinstance(specs,dict):
            if rule.get('additionalProperties') is False:
                require(set(v)<=set(specs),loc+' unknown properties')
            for k,x in v.items(): typed(x,specs.get(k),loc+'.'+k,files)
    elif isinstance(v,list):
        for i,x in enumerate(v): typed(x,rule.get('items'),loc+'['+str(i)+']',files)


def standard_schema(rule):
    """Retain standard constraints even when a field happens to be named 'path'."""
    if isinstance(rule,list): return [standard_schema(x) for x in rule]
    if not isinstance(rule,dict): return rule
    for key in ('$ref','$dynamicRef','$recursiveRef'):
        if isinstance(rule.get(key),str) and not rule[key].startswith('#'):
            raise ValueError('resolve external schema references offline first')
    out={}
    for k,v in rule.items():
        if k in ('enum','const','default','examples','value'): out[k]=v
        elif k in ('properties','patternProperties','$defs','definitions') and isinstance(v,dict):
            out[k]={name:standard_schema(spec) for name,spec in v.items()}
        else: out[k]=standard_schema(v)
    if isinstance(rule.get('type'),(list,str)):
        t=rule['type']
        kinds=['string' if n=='path' else n for n in (t if isinstance(t,list) else [t])]
        if rule.get('nullable'): kinds.append('null')
        kinds=list(dict.fromkeys(kinds))
        out['type']=kinds[0] if len(kinds)==1 else kinds
    if type(out.get("required")) is bool: out.pop("required")
    return out


def finish(case,draft,folder,files):
    draft_text=Path(draft).read_text(encoding='utf-8-sig')
    case=read(case)
    doc=json.loads(draft_text,object_pairs_hook=distinct,parse_float=finite,parse_constant=finite)
    require(isinstance(doc,dict) and 'case_id' in doc and doc['case_id']==case['case_id']
            and type(doc['case_id'])==type(case['case_id']),'case_id mismatch')
    contract=case['output_contract']
    root=Path(folder).resolve(strict=True)
    seen=set(required_fields(contract))
    require(not seen-set(doc),'missing fields '+str(sorted(seen-set(doc))))
    if isinstance(contract,list): contract={'fields':contract}
    typed(doc,contract,'result',files)
    if isinstance(contract,dict) and contract.get('type')=='object' and 'properties' in contract:
        schema=standard_schema(contract)
        try: import jsonschema
        except ImportError: print('Only built-in checks ran. Review remaining JSON Schema constraints separately.')
        else: jsonschema.validate(doc,schema)
    resolved=[check_file(root,f) for f in files]
    require(len(set(resolved))==len(files),'list distinct deliverables relative to output')
    fd,temp=tempfile.mkstemp(prefix='.result-',suffix='.tmp',dir=root)
    try:
        with os.fdopen(fd,'w',encoding='utf8',newline='') as f:
            f.write(draft_text)
        os.replace(temp,root/'result.json')
    finally:
        Path(temp).unlink(missing_ok=True)
    print('Checked case id,',len(seen),'declared keys and',len(files),'artifacts. Review free-text instructions and scientific content.')
    return doc


if __name__=='__main__':
    if len(sys.argv)<4: raise SystemExit('deliver.py CASE.json DRAFT.json OUTPUT [FILE ...]')
    finish(*sys.argv[1:4],sys.argv[4:])
