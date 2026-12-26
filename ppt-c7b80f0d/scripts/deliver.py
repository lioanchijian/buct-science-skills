"""Check a real case, the proposed result and the files named on the command line."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
import json, math, os, re, sys, tempfile, zipfile
import argparse,fnmatch,shutil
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
    if ext=='.json':read(p)
    if ext in ('.jpg','.jpeg','.png','.tiff','.tif','.webp','.gif'):
        from PIL import Image
        with Image.open(p) as im:
            require(im.format=={'.jpg':'JPEG','.tif':'TIFF'}.get(ext,ext[1:].upper()),'image format mismatch')
            im.verify()
        with Image.open(p) as im:
            for i in range(getattr(im,'n_frames',1)):
                im.seek(i)
                im.load()
    if ext=='.pdf':
        from pdf_api import fitz
        with fitz.open(p) as pdf:
            require(pdf.is_pdf and not pdf.needs_pass and len(pdf)>0 and not pdf.is_repaired,'invalid or repaired PDF')
            for page in pdf:
                require(not page.rect.is_empty,'empty page bounds')
                scale=min(.35,720/max(page.rect.width,page.rect.height))
                page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
    if ext=='.pptx':
        import collections.abc
        from pptx import Presentation
        prs=Presentation(p)
        require(len(prs.slides)>0,'empty slide deck')
        for slide in prs.slides:
            for shape in slide.shapes:
                if shape.has_chart:list(shape.chart.series)
                if shape.has_table:list(shape.table.rows)
    if ext=='.xlsx':
        from openpyxl import load_workbook
        book=load_workbook(p,read_only=True,data_only=True)
        try:
            for sheet in book:
                for row in sheet.values:pass
        finally:book.close()
    if ext=='.docx':
        from docx import Document
        Document(p)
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
    if ('path' in types or rule.get('format') in ('file-path','output-path','artifact-path') or
            rule.get('x-artifact') is True) and v is not None:
        require(isinstance(v,str) and v in files,loc+' unverified file')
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


def pattern(name,rule):
    """Component globs. A single star cannot accidentally admit nested files."""
    def parts(path,mask):
        if not mask:return not path
        if mask[0]=='**':
            return parts(path,mask[1:]) or bool(path and parts(path[1:],mask))
        return bool(path and fnmatch.fnmatchcase(path[0],mask[0]) and parts(path[1:],mask[1:]))
    return parts(name.split('/'),rule.split('/'))


def inventory(folder,contract,files):
    if not isinstance(contract,dict):return
    has_allowlist='allowed_files' in contract
    allowed=contract.get('allowed_files',[])
    required=contract.get('required_files') or []
    for names in (allowed,required):
        require(isinstance(names,list) and all(isinstance(v,str) and v and not PureWindowsPath(v).anchor
                and '..' not in PureWindowsPath(v).parts for v in names),'review file list syntax')
    present={'result.json'}
    for p in folder.rglob('*'):
        require(not p.is_symlink(),'do not deliver links')
        if p.is_file():present.add(p.relative_to(folder).as_posix())
    if has_allowlist:
        unexpected=[n for n in present-{'result.json'} if not any(pattern(n,p) for p in allowed)]
        require(not unexpected,'unexpected files '+str(sorted(unexpected)))
    for p in required:
        matches=[n for n in present if pattern(n,p)]
        require(matches,'missing required file '+p)
        for n in matches:
            if n!='result.json':check_file(folder,n)
    for n in present-{'result.json'}:
        if n not in files:check_file(folder,n)


def check_presentation_files(doc,files,casefile=None,root=None,version=None):
    """Validate referenced files and never infer completion from a self-declared flag."""
    names=set(files)
    if 'status' in doc:
        state=doc['status']
        require(isinstance(state,str) and state in ('complete','partial','failed','incomplete','needs_review','blocked'),
                'unknown delivery status')
        if state=='complete':
            require(version is not None and root is not None and casefile is not None,
                    'complete requires source, rendering and audit via --evidence VERSION')
            from completion import validate_complete
            validate_complete(casefile,version,root,files,doc)
    def check(obj,keys,location):
        if not isinstance(obj,dict):return
        for key in keys:
            v=obj.get(key)
            if isinstance(v,str) and Path(v).suffix.lower() in ('.pptx','.pdf','.json','.png'):
                require(v in names,location+'.'+key+' points to an undelivered file '+v)
    check(doc,('editable_source','export_artifact','presentation','presentation_file','presentation_path',
               'deck','deck_file','deck_path','pptx','pptx_file','slides_file','output_deck',
               'export','export_file','pdf','pdf_file','exported_pdf'),'result')
    check(doc.get('compliance_checks'),('audit','mapping','plan'),'result.compliance_checks')
    for key in ('slides','page_audit','slide_map'):
        pages=doc.get(key)
        if isinstance(pages,list):
            for i,pg in enumerate(pages):
                if isinstance(pg,dict):check(pg.get('render'),('png',),f'result.{key}[{i}].render')
    for key in ('preview','previews','rendering','render'):
        preview=doc.get(key)
        if not isinstance(preview,dict):continue
        check(preview,('pdf',),'result.'+key)
        if isinstance(preview.get('pages'),list):
            for i,pg in enumerate(preview['pages']):check(pg,('png',),f'result.{key}.pages[{i}]')


def finish(case,draft,folder,files,version=None):
    casefile=Path(case)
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
    if not isinstance(contract,dict):raise ValueError('Unknown output contract')
    schema=standard_schema(contract)
    if 'properties' not in schema and isinstance(schema.get('fields'),(dict,list)):
        fields=schema['fields']
        schema['properties']=fields if isinstance(fields,dict) else {
            f.get('name',f.get('key',f.get('field'))):f for f in fields if isinstance(f,dict)}
    try:import jsonschema
    except ImportError as e:raise ValueError('Blocked. Install jsonschema>=4.4 before validating the result.') from e
    cls=jsonschema.validators.validator_for(schema)
    if '$schema' in schema:
        known=cls.META_SCHEMA.get('$id',cls.META_SCHEMA.get('id',''))
        require(known and schema['$schema'].rstrip('#')==known.rstrip('#'),'unsupported schema draft')
    cls.check_schema(schema)
    cls(schema,format_checker=jsonschema.FormatChecker()).validate(doc)
    resolved=[check_file(root,f) for f in files]
    require(len(set(resolved))==len(files),'list distinct deliverables relative to output')
    inventory(root,contract,files)
    check_presentation_files(doc,files,casefile,root,version)
    fd,temp=tempfile.mkstemp(prefix='.result-',suffix='.tmp',dir=root)
    try:
        with os.fdopen(fd,'w',encoding='utf8',newline='') as f:
            f.write(draft_text)
        os.replace(temp,root/'result.json')
    finally:
        Path(temp).unlink(missing_ok=True)
    print('Checked case id,',len(seen),'declared keys and',len(files),'artifacts. Review free-text instructions and scientific content.')
    return doc


def collect(case,draft,folder,files,source,version=None):
    """Export selected artifacts only. Validate before populating a clean destination."""
    root=Path(source).resolve(strict=True)
    output=Path(folder).resolve()
    require(root!=output and root not in output.parents and output not in root.parents,'keep work and output separate')
    require(not output.exists() or (output.is_dir() and not any(output.iterdir())),'use a fresh output directory')
    require(len(set(files))==len(files),'duplicate file')
    output.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage=Path(tmp)
        for name in files:
            require(name==Path(name).as_posix() and '\\' not in name and name!='result.json','use relative file names with /')
            path=check_file(root,name)
            require((root/name)==path and not (root/name).is_symlink(),'no linked artifacts')
            dest=stage/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as f:f.write(path.read_bytes())
        result=finish(case,draft,stage,files,version)
        output.mkdir(exist_ok=True)
        require(not any(output.iterdir()),'output changed during checks')
        for name in [*files,'result.json']:
            dest=output/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as f:
                with (stage/name).open('rb') as readback:shutil.copyfileobj(readback,f)
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Validate a draft, its output contract and the final file list')
    parser.add_argument('case')
    parser.add_argument('draft')
    parser.add_argument('output')
    parser.add_argument('files',nargs='*')
    parser.add_argument('--from',dest='source',help='Collect only the named artifacts from a separate working folder')
    parser.add_argument('--evidence',type=Path,help='Original generated version directory, mandatory for complete')
    args=parser.parse_intermixed_args()
    if args.source:collect(args.case,args.draft,args.output,args.files,args.source,args.evidence)
    else:finish(args.case,args.draft,args.output,args.files,args.evidence)
