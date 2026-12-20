"""Check a real case, the proposed result and the files named on the command line."""
import json, math, os, sys, tempfile, zipfile
from pathlib import Path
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
    require(isinstance(name,str) and name and not Path(name).is_absolute(),'use output-relative filenames')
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
    if 'const' in rule: require(v==rule['const'],loc+' differs from const')
    if 'value' in rule: require(v==rule['value'],loc+' differs from required value')
    if isinstance(rule.get('enum'),list): require(v in rule['enum'],loc+' outside enum')
    if 'path' in types and v is not None: require(v in files,loc+' unverified file')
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


def finish(case,draft,folder,files):
    case,doc=read(case),read(draft)
    require(isinstance(doc,dict) and 'case_id' in doc and doc['case_id']==case['case_id']
            and type(doc['case_id'])==type(case['case_id']),'case_id mismatch')
    contract=case['output_contract']
    root=Path(folder).resolve(strict=True)
    seen=set(required_fields(contract))
    require(not seen-set(doc),'missing fields '+str(sorted(seen-set(doc))))
    if isinstance(contract,list): contract={'fields':contract}
    typed(doc,contract,'result',files)
    if isinstance(contract,dict) and contract.get('type')=='object' and 'properties' in contract:
        if '"$ref"' not in json.dumps(contract) and '"path"' not in json.dumps(contract):
            try: import jsonschema
            except ImportError: print('Review additional JSON Schema constraints separately.')
            else: jsonschema.validate(doc,contract)
    require(files and len(set(files))==len(files),'list distinct deliverables relative to output')
    for f in files: check_file(root,f)
    fd,temp=tempfile.mkstemp(prefix='.result-',suffix='.tmp',dir=root)
    with os.fdopen(fd,'w',encoding='utf8') as f:
        json.dump(doc,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write('\n')
    os.replace(temp,root/'result.json')
    print('Checked case id,',len(seen),'declared keys and',len(files),'artifacts. Review free-text instructions and scientific content.')
    return doc


if __name__=='__main__':
    if len(sys.argv)<5: raise SystemExit('deliver.py CASE.json DRAFT.json OUTPUT FILE [FILE ...]')
    finish(*sys.argv[1:4],sys.argv[4:])
