"""Opt-in field-level storage repairs; no inferred values, guessed units or OCR."""
import re
import unicodedata as ud
from collections import defaultdict
from decimal import Decimal
import json
from pathlib import Path


def decode_text(path, encoding=None):
    """Decode a text table (explicit encoding or BOM sniffing) and reject NULs left by bad decodes."""
    data=Path(path).read_bytes()
    if encoding:
        name=encoding
    elif data.startswith(b'\xff\xfe') or data.startswith(b'\xfe\xff'):
        name='utf-16'
    elif data.startswith(b'\xef\xbb\xbf'):
        name='utf-8-sig'
    else:
        name='utf-8'
    try:
        text=data.decode(name)
    except UnicodeDecodeError as exc:
        raise ValueError('cannot decode '+Path(path).name+' as '+name+': '+str(exc))
    if '\x00' in text:
        raise ValueError('NUL character after decoding '+Path(path).name+'; check encoding and separator settings')
    return text,name

# Avoid broad NFKC, which would turn an exponent in a unit into a normal digit.
WIDE = {ord(s)+0xFEE0:ord(s) for s in
        '0123456789+-.,%/<>^=()ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'}
POWER = str.maketrans('⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹', '+-0123456789')
INVISIBLE = dict.fromkeys(map(ord,'\u200b\u200c\u200d\ufeff'))
OPTIONS = {'ref','width','zero_width','group','powers','footnotes','embedded_units','allow_embedded_only',
           'unit_recode','value_recode','unit_aliases','value_aliases'}


def unit_key(s):
    return ud.normalize('NFC',s.strip()).replace('µ','μ')


def check_rule(m):
    if 'repair' not in m:
        return
    spec=m['repair']
    if not isinstance(spec,dict) or not str(spec.get('ref') or '').strip():
        raise ValueError('cite the work order for every storage repair')
    if set(spec)-OPTIONS:
        raise ValueError('unknown repair options '+str(set(spec)-OPTIONS))
    for key in ('width','zero_width','powers','allow_embedded_only'):
        if key in spec and type(spec[key]) is not bool:
            raise ValueError('expected Boolean '+key)
    if 'group' in spec:
        group=spec['group']
        if group not in (',','.',' ','\u00a0','\u202f',"'") or group==m.get('decimal','.'):
            raise ValueError('ambiguous thousands separator')
    for option in ('unit_recode','value_recode'):
        if option in spec and spec[option] not in (['latin1','utf-8'],['cp1252','utf-8']):
            raise ValueError('unsupported reversible recode')
    if spec.get('allow_embedded_only') and not spec.get('embedded_units'):
        raise ValueError('declare embedded units before accepting a suffix alone')
    units={unit_key(u) for u in m['units']}
    for key in ('footnotes','embedded_units'):
        a=spec.get(key,[])
        if not isinstance(a,list) or any(not isinstance(v,str) or not v.strip() for v in a) or len(a)!=len(set(a)):
            raise ValueError('declare unique, nonempty '+key)
    for v in spec.get('embedded_units',[]):
        if unit_key(v) not in units or v[0].isdigit() or v!=v.strip():
            raise ValueError('undefined embedded unit '+v)
    for v in spec.get('footnotes',[]):
        if any(c.isdigit() or c in '.+-−,/<>≤≥%' for c in v) or unit_key(v) in units or v!=v.strip():
            raise ValueError('ambiguous footnote '+v)
    for k,v in spec.get('unit_aliases',{}).items():
        if not k.strip() or unit_key(k) in units or unit_key(v) not in units:
            raise ValueError('ambiguous unit alias')
    # Literal value aliases may classify damaged missing-value labels only.
    for k,v in spec.get('value_aliases',{}).items():
        if (not k.strip() or v not in m.get('codes',{}) or k in m.get('codes',{})
            or re.fullmatch(r'[−+\-]?[0-9.,]+(?:[Ee][−+\-]?[0-9]+)?',k.strip().translate(WIDE))):
            raise ValueError('value aliases may only restore missing codes')


def repair_unit(unit,spec,units,step):
    """Light spelling repairs that never change which unit is meant."""
    if spec.get('zero_width'):
        unit=step('unit','zero_width',unit,unit.translate(INVISIBLE).strip())
    if spec.get('width'):
        unit=step('unit','width',unit,unit.translate(WIDE))
    if unit_key(unit) not in units and spec.get('unit_recode'):
        first,second=spec['unit_recode']
        try:
            v=unit.encode(first).decode(second)
            if unit_key(v) in units and v.encode(second).decode(first)==unit:
                unit=step('unit','recode',unit,v)
        except UnicodeError:
            pass
    if unit in spec.get('unit_aliases',{}):
        unit=step('unit','alias',unit,spec['unit_aliases'][unit])
    return unit


def representative(row):
    loc=row['source']
    sid=row.get('source_id','')
    if sid.strip():
        return (0,sid,row['value'],row['unit'],row.get('half_value',''),source_rank(loc))
    return (1,source_rank(loc))


def source_rank(loc):
    """Stable source order so row order never changes which duplicate is kept."""
    try:
        v=json.loads(loc)
    except (TypeError,ValueError):
        return ('2','','','',str(loc))
    if isinstance(v,list) and len(v)==3:
        table,row,col=v
        r=str(row)
        key=(0,int(r)) if re.fullmatch(r'-?[0-9]{1,128}',r) else (1,r)
        return ('0',str(table),key,str(col),str(loc))
    return ('1','','',str(v),str(loc))

PLUSMINUS=re.compile(r'^(?P<c>[^±]+?)\s*(?:±|\+/-)\s*(?P<h>[^±]+?)$')

def uncertainty_parts(text,m):
    """Return (center,half) when plusminus is declared and text is an interval; 'invalid' if malformed."""
    if not m.get('plusminus'): return None
    if '±' not in text and '+/-' not in text: return None
    hit=PLUSMINUS.fullmatch(text.strip())
    if not hit: return 'invalid'
    c,h=hit.group('c').strip(),hit.group('h').strip()
    if not c or not h or any(x in y for x in ('±','+/-') for y in (c,h)): return 'invalid'
    return c,h

def code_spelling(key,m):
    """Normalize a numeric sentinel spelling with the rule's own declared syntax."""
    s=key.strip()
    spec=m.get('repair',{})
    if not isinstance(spec,dict):
        spec={}
    if spec.get('width'):
        s=s.translate(WIDE)
    if spec.get('powers'):
        match=re.fullmatch(r'(.+?)\s*[×xX·]\s*10(?:\s*\^\s*([−+\-]?[0-9]+)|([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))',s)
        if match and not re.search('[eE]',match[1]):
            exponent=(match[2] or match[3]).translate(POWER).replace('−','-')
            s=match[1].rstrip()+'E'+exponent
    g=spec.get('group')
    if g and g in s:
        rx=(r'[+−-]?[0-9]{1,3}(?:'+re.escape(g)+r'[0-9]{3})+(?:'
            +re.escape(m.get('decimal','.'))+r'[0-9]+)?(?:[Ee][+−-]?[0-9]+)?')
        if not re.fullmatch(rx,s):
            raise ValueError('ambiguous grouping in numeric sentinel')
        s=s.replace(g,'')
    return s


def repair(raw,raw_unit,m):
    """Return parsed spelling, unit, an ordered audit trail and a blocking flag."""
    spec=m.get('repair',{})
    text=raw.strip()
    unit=raw_unit.strip()
    log=[]
    def step(field,op,old,new):
        if old!=new:
            log.append(dict(field=field,op=op,before=old,after=new))
        return new

    if not spec:
        return text,unit,log,None
    units={unit_key(k) for k in m['units']}
    # Exact missing codes take precedence over any value repair, but a damaged unit
    # spelling is still recoverable and must be reported alongside the code.
    if not text or text in m.get('codes',{}):
        unit=repair_unit(unit,spec,units,step)
        return text,unit,log,None
    if spec.get('zero_width'):
        text=step('value','zero_width',text,text.translate(INVISIBLE).strip())
    if spec.get('value_recode'):
        first,second=spec['value_recode']
        try:
            v=text.encode(first).decode(second)
            if v.encode(second).decode(first)==text:
                text=step('value','recode',text,v)
        except UnicodeError:
            pass
    if text in m.get('codes',{}):
        unit=repair_unit(unit,spec,units,step)
        return text,unit,log,None
    if spec.get('width'):
        text=step('value','width',text,text.translate(WIDE))
    unit=repair_unit(unit,spec,units,step)
    for suffix in sorted(spec.get('footnotes',[]),key=len,reverse=True):
        # A letter footnote glued to another letter belongs to the word, not to a note:
        # the g in kPag or the g in mg is part of the unit token.
        if not text.endswith(suffix) or text==suffix or text in m.get('codes',{}):
            continue
        if suffix.isalpha() and len(text)>len(suffix) and text[-len(suffix)-1].isalpha():
            continue
        text=step('value','footnote',text,text[:-len(suffix)].rstrip())
        break
    if text in spec.get('value_aliases',{}):
        text=step('value','restore_code',text,spec['value_aliases'][text])
    if not text or text in m.get('codes',{}):
        return text,unit,log,None
    for suffix in sorted(spec.get('embedded_units',[]),key=len,reverse=True):
        if text.endswith(suffix):
            stem=text[:-len(suffix)].rstrip()
            for mark in sorted(spec.get('footnotes',[]),key=len,reverse=True):
                if stem.endswith(mark) and stem[:-len(mark)].rstrip()[-1:].isdigit():
                    stem=stem[:-len(mark)].rstrip()
                    text=step('value','footnote_before_unit',text,stem+' '+suffix)
                    break
            # Only recognize a separated, dictionary-listed missing token.
            coded=bool(stem and stem in m.get('codes',{}) and text[:-len(suffix)][-1:].isspace())
            if not stem or not (coded or stem[-1].isdigit() or stem[-1] in '.,'):
                continue
            if not unit and spec.get('allow_embedded_only'):
                unit=step('unit','from_suffix',unit,suffix)
            if unit_key(unit)!=unit_key(suffix):
                return text,unit,log,'unit_conflict'
            text=step('value','unit_suffix',text,stem)
            break
    if spec.get('powers') and m.get('plusminus'):
        shared=re.fullmatch(r'\(([^()]+)\)\s*[×xX·]\s*10(?:\s*\^\s*([−+\-]?[0-9]+)|([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))',text)
        if shared:
            pair=uncertainty_parts(shared[1],m)
            if not isinstance(pair,tuple):return text,unit,log,'parse_error'
            exponent=(shared[2] or shared[3]).translate(POWER).replace('−','-')
            # Validate the unscaled mantissas first; a missing code is not a number.
            expanded=[]
            def decimal_token(v):
                return Decimal(v.replace('−','-').replace(m.get('decimal','.'),'.'))
            for side in pair:
                plain,u,_,issue=repair(side,unit,dict(m,plusminus=None))
                if issue or u!=unit:return text,unit,log,issue or 'unit_conflict'
                if plain in m.get('codes',{}):return text,unit,log,'missing_component'
                if not re.fullmatch(r'[+−-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)',plain):
                    return text,unit,log,'parse_error'
                if m.get('numeric_codes'):
                    for code in m.get('codes',{}):
                        try: same=decimal_token(code_spelling(code,m))==decimal_token(plain)
                        except ArithmeticError:continue
                        if same:return text,unit,log,'missing_component'
                expanded.append(plain+'E'+exponent)
            text=step('value','shared_power10',text,' ± '.join(expanded))
    parts=uncertainty_parts(text,m)
    if isinstance(parts,tuple):
        # Apply numeric syntax to each side, without treating a space around ± as a thousands separator.
        repaired=[]
        for part in parts:
            val,u,_,problem=repair(part,unit,dict(m,plusminus=None))
            if problem or u!=unit:
                return text,unit,log,problem or 'unit_conflict'
            repaired.append(val)
        if tuple(repaired)!=parts:
            text=step('value','uncertainty_components',text,' ± '.join(repaired))
        return text,unit,log,None
    censored=re.match(r'^(?:<=|>=|<|>|≤|≥)\s*',text)
    prefix=censored[0] if censored else ''
    body=text[len(prefix):]
    if spec.get('powers'):
        match=re.fullmatch(r'(.+?)\s*[×xX·]\s*10(?:\s*\^\s*([−+\-]?[0-9]+)|([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))',body)
        if match and not re.search('[eE]',match[1]):
            exponent=(match[2] or match[3]).translate(POWER).replace('−','-')
            body=match[1].rstrip()+'E'+exponent
            text=step('value','power10',text,prefix+body)
    g=spec.get('group')
    if g and g in body:
        rx=(r'[+−-]?[0-9]{1,3}(?:'+re.escape(g)+r'[0-9]{3})+(?:'
            +re.escape(m.get('decimal','.'))+r'[0-9]+)?(?:[Ee][+−-]?[0-9]+)?')
        if not re.fullmatch(rx,body):
            return text,unit,log,'bad_grouping'
        text=step('value','thousands',text,prefix+body.replace(g,''))
    return text,unit,log,None


def repair_half(row,unit,m,log):
    if not row.get('half_column'):return '',None
    half,u,steps,blocked=repair(row['half_value'],unit,dict(m,plusminus=None))
    log.extend(dict(v,field='half_value') for v in steps if v['field']=='value')
    return half,blocked or ('unit_conflict' if u!=unit else None)


def relations(rows,specs):
    """Evaluate declared cross-column comparisons within each original row, before dedup."""
    if not specs: return []
    groups=defaultdict(dict)
    for r in rows:
        tag,index,col=json.loads(r['source'])
        record=groups[tag,index]
        if col in record: raise ValueError('duplicate source column')
        record[col]=r
    events=[]
    used=set()
    for spec in specs:
        name=spec['id']
        hold=spec.get("hold","both")
        if hold not in ("left","right","both") or set(spec)-{"id","ref","op","left","right","hold","table"}:
            raise ValueError("invalid cross-column policy "+name)
        if (not re.fullmatch(r'[\w.-]+',name) or name in used or not spec.get('ref') or
                spec['op'] not in ['<=','<','==','>=','>'] or spec['left']==spec['right']):
            raise ValueError('invalid cross-column constraint '+name)
        used.add(name)
        for pair,record in groups.items():
            if "table" in spec and pair[0]!=spec["table"]: continue
            left,right=[record[k] for k in (spec['left'],spec['right'])]
            state='unavailable'
            if left['qc']==right['qc']=='ok':
                if unit_key(left['target'])!=unit_key(right['target']):
                    raise ValueError('cross-column comparison requires identical target units')
                a,b=Decimal(left['candidate']),Decimal(right['candidate'])
                ok={'<=':a<=b,'<':a<b,'==':a==b,'>=':a>=b,'>':a>b}[spec['op']]
                state='pass' if ok else 'fail'
            events.append(dict(rule=name,ref=spec['ref'],status=state,hold=hold,
                               left=left['source'],right=right['source'],op=spec['op']))
        if groups and not any(e["rule"]==name for e in events):
            raise ValueError("no rows matched cross-column rule "+name)
    # Apply the holds simultaneously so changing rule order cannot change eligibility.
    idx={r['source']:r for r in rows}
    for e in events:
        if e['status']=='fail':
            for k in (['left','right'] if e['hold']=='both' else [e['hold']]):
                r=idx[e[k]]
                flag='relation:'+e['rule']
                r['qc']=flag if r['qc']=='ok' else r['qc']+'|'+flag
    return events
