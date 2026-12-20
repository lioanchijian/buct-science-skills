"""Opt-in field-level storage repairs; no inferred values, guessed units or OCR."""
import re
import unicodedata as ud
from collections import defaultdict
from decimal import Decimal
import json

# Avoid broad NFKC, which would turn an exponent in a unit into a normal digit.
WIDE = str.maketrans('０１２３４５６７８９＋－．，％Ｅｅ', '0123456789+-.,%Ee')
POWER = str.maketrans('⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹', '+-0123456789')
OPTIONS = {'ref','width','group','powers','footnotes','embedded_units','allow_embedded_only',
           'unit_recode','unit_aliases','value_aliases'}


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
    for key in ('width','powers','allow_embedded_only'):
        if key in spec and type(spec[key]) is not bool:
            raise ValueError('expected Boolean '+key)
    if 'group' in spec:
        group=spec['group']
        if group not in (',','.',' ','\u00a0','\u202f',"'") or group==m.get('decimal','.'):
            raise ValueError('ambiguous thousands separator')
    if 'unit_recode' in spec:
        if spec['unit_recode'] not in (['latin1','utf-8'],['cp1252','utf-8']):
            raise ValueError('unsupported reversible recode')
    units={unit_key(u) for u in m['units']}
    for key in ('footnotes','embedded_units'):
        a=spec.get(key,[])
        if not isinstance(a,list) or any(not isinstance(v,str) or not v.strip() for v in a) or len(a)!=len(set(a)):
            raise ValueError('declare unique, nonempty '+key)
    for v in spec.get('embedded_units',[]):
        if unit_key(v) not in units or v[0].isdigit():
            raise ValueError('undefined embedded unit '+v)
    for v in spec.get('footnotes',[]):
        if any(c.isdigit() or c in '.+-−,/<>≤≥%' for c in v) or unit_key(v) in units:
            raise ValueError('ambiguous footnote '+v)
    for k,v in spec.get('unit_aliases',{}).items():
        if not k.strip() or unit_key(k) in units or unit_key(v) not in units:
            raise ValueError('ambiguous unit alias')
    # Literal value aliases may classify damaged missing-value labels only.
    for k,v in spec.get('value_aliases',{}).items():
        if not k.strip() or v not in m.get('codes',{}) or k in m.get('codes',{}):
            raise ValueError('value aliases may only restore missing codes')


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

    # Exact missing codes take precedence even over a superficially plausible repair.
    if not spec or not text or text in m.get('codes',{}):
        return text,unit,log,None
    units={unit_key(k) for k in m['units']}
    if spec.get('width'):
        text=step('value','width',text,text.translate(WIDE))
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
    for suffix in sorted(spec.get('footnotes',[]),key=len,reverse=True):
        if text.endswith(suffix):
            text=step('value','footnote',text,text[:-len(suffix)].rstrip())
            break
    if text in spec.get('value_aliases',{}):
        text=step('value','restore_code',text,spec['value_aliases'][text])
    if not text or text in m.get('codes',{}):
        return text,unit,log,None
    for suffix in sorted(spec.get('embedded_units',[]),key=len,reverse=True):
        if text.endswith(suffix):
            stem=text[:-len(suffix)].rstrip()
            if not stem or not (stem[-1].isdigit() or stem[-1] in '.,'):
                continue
            if not unit and spec.get('allow_embedded_only'):
                unit=step('unit','from_suffix',unit,suffix)
            if unit_key(unit)!=unit_key(suffix):
                return text,unit,log,'unit_conflict'
            text=step('value','unit_suffix',text,stem)
            break
    if text.startswith(('<','>','≤','≥')):
        return text,unit,log,None
    if spec.get('powers'):
        match=re.fullmatch(r'(.+?)\s*[×xX·]\s*10(?:\s*\^\s*([−+\-]?[0-9]+)|([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))',text)
        if match and not re.search('[eE]',match[1]):
            exponent=(match[2] or match[3]).translate(POWER).replace('−','-')
            text=step('value','power10',text,match[1].rstrip()+'E'+exponent)
    g=spec.get('group')
    if g and g in text:
        rx=(r'[+−-]?[0-9]{1,3}(?:'+re.escape(g)+r'[0-9]{3})+(?:'
            +re.escape(m.get('decimal','.'))+r'[0-9]+)?(?:[Ee][+−-]?[0-9]+)?')
        if not re.fullmatch(rx,text):
            return text,unit,log,'bad_grouping'
        text=step('value','thousands',text,text.replace(g,''))
    return text,unit,log,None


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
        if (not re.fullmatch(r'[\w.-]+',name) or name in used or not spec.get('ref') or
                spec['op'] not in ['<=','<','==','>=','>'] or spec['left']==spec['right']):
            raise ValueError('invalid cross-column constraint '+name)
        used.add(name)
        for pair,record in groups.items():
            left,right=[record[k] for k in (spec['left'],spec['right'])]
            state='unavailable'
            if left['qc']==right['qc']=='ok':
                if unit_key(left['target'])!=unit_key(right['target']):
                    raise ValueError('cross-column comparison requires identical target units')
                a,b=Decimal(left['candidate']),Decimal(right['candidate'])
                ok={'<=':a<=b,'<':a<b,'==':a==b,'>=':a>=b,'>':a>b}[spec['op']]
                state='pass' if ok else 'fail'
            events.append(dict(rule=name,ref=spec['ref'],status=state,
                               left=left['source'],right=right['source'],op=spec['op']))
    # Apply the holds simultaneously so changing rule order cannot change eligibility.
    idx={r['source']:r for r in rows}
    for e in events:
        if e['status']=='fail':
            for k in ['left','right']:
                r=idx[e[k]]
                flag='relation:'+e['rule']
                r['qc']=flag if r['qc']=='ok' else r['qc']+'|'+flag
    return events
