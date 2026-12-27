"""Bind measured values to the settings in the same supported observation.

No cross-product of temperatures, timepoints and readings across citations.
Only explicit setting syntax is interpreted. Conditions on axes and table headers
are scoped to their point/cell. Unresolved associations require review.
"""
import re
from collections import defaultdict
from decimal import Decimal
from claim_check import normalized, observations, header_unit, bind_unit, quantity, local_group

AT=re.compile(r'(?:\b(?:at|after|before|following|under|during|for|by|within|post|pre|timepoint|time point|temperature of|pressure of)\s*[:=]?\s*|(?:在|经|温度为|压力为|时刻为|经过|第|反应|持续)\s*)$',re.I)
POST=re.compile(r'^\s*(?:后|前|下|时|条件下|处|时刻|温度下|压力下|时点|时段|(?:after|before|post|pre)\b)',re.I)
TIME={'h':3600,'min':60,'s':1,'ms':Decimal('0.001'),'μs':Decimal('0.000001')}
PRESSURE={'Pa':1,'kPa':1000,'MPa':1000000}
GROUP_ZH=re.compile(r'(?:对照|实验|试验|治疗|处理|干预|空白|观察|样本|模型|安慰剂|控制|暴露|[甲乙丙丁戊己庚辛壬癸A-Za-z])组')
DIVIDE=re.compile(r'[,，]?\s*(?:\b(?:whereas|while|but|and|versus|vs)\b|而(?=在|于|第)|但(?:是)?)\s*',re.I)
def keytext(number):
    if not number:return '0'
    return format(number.normalize(),'f') if abs(number.adjusted())<18 else str(number.normalize())

def setting(key,unit,prefix,tail,heading):
    if unit not in TIME and unit not in PRESSURE and unit not in ('°C','K'):return ''
    suffix=tail.strip()
    if not (heading or AT.search(prefix) or POST.match(suffix)
            or (suffix.startswith((',',':')) and not prefix.strip())):return ''
    v=key[1]
    if unit in TIME:
        before=re.search(r'(?:\bbefore|\bpre)\s*$',prefix,re.I) or suffix.startswith('前')
        family='before' if before else 'time'
        v=v*TIME[unit]
    elif unit in PRESSURE:family='pressure';v=v*PRESSURE[unit]
    else:family=unit
    return family+':'+key[0]+keytext(v)

def numeric_tags(text,heading=False):
    """Return setting tokens separately from outcomes. Do not use a result as a setting."""
    text=normalized(text)
    hits=list(observations(text,True))
    found={}
    for key,raw,u,pos in hits:
        tail=text[pos:].lstrip()[len(raw):].lstrip()
        if u and tail.startswith(u):tail=tail[len(u):]
        tag=setting(key,u,text[:pos],tail,heading or (len(hits)==1 and not text[:pos].strip() and not tail.strip()))
        if tag:found[pos]=tag
    return found

def split_observations(line):
    # Keep introductory settings with their associated outcomes. Splitting every
    # comma would detach "at 25 °C," from the mass that follows it.
    start=0
    for cut in DIVIDE.finditer(line):
        first=line[start:cut.start()]
        second=line[cut.end():]
        contexts=numeric_tags(first)
        if any(pos not in contexts for _,_,_,pos in observations(first,True)) and any(observations(second)):
            yield first
            start=cut.end()
    yield line[start:]

def comparable(key,u):
    if key[2]:return (key[2],),key[0],key[1]
    q=quantity(key,u)
    if q:return q[1],q[0],q[2]
    if not u:return None
    return (u,),key[0],key[1]

def zh_group(line):
    found={m[0].casefold() for m in GROUP_ZH.finditer(line)}
    return next(iter(found)) if len(found)==1 else ''

def joint_review(pg,text,positions,titles,names,contexts,conditions,clauses,concern,checks):
    def scope(line,heading=False):
        return tuple(sorted(set(conditions(line))|set(numeric_tags(line,heading).values())))
    def records(line,unit='',label='',inherited=()):
        line=normalized(line)
        settings=numeric_tags(line)
        tags=scope(line) or inherited
        for key,raw,u,pos in observations(line,True):
            if pos in settings:continue
            bound=bind_unit(key,u,unit)
            val=comparable(*bound) if bound else None
            if not val:continue
            group=label or zh_group(line) or local_group(line[:pos],names)
            yield val,group,tags,raw
    facts=defaultdict(list)
    for i,ref in enumerate(pg['sources'],1):
        if ref.get('quote_check')!='matched':continue
        explicit=normalized(ref.get('evidence_group','')).strip().casefold()
        for line in clauses(ref.get('quote','')):
            for segment in split_observations(line):
                for val,group,tags,raw in records(segment,header_unit(ref.get('evidence_unit')),explicit):
                    facts[val[0]].append((val,group,tags,i))
    if not facts:return
    heading=scope(' '.join(text.get(t,'') for t in sorted(titles)))
    def assess(where,line,val,group,tags,raw):
        pool=facts.get(val[0],())
        if not pool:return
        # A specific label constrains the candidate observations. An unknown
        # generic label such as "mean" is not a new experimental group.
        group_match=[x for x in pool if group and x[1]==group]
        if group_match:pool=group_match
        tagged={x[2] for x in pool if x[2]}
        if not tagged and not (group and GROUP_ZH.fullmatch(group)):return
        if group and GROUP_ZH.fullmatch(group) and not group_match and any(GROUP_ZH.fullmatch(x[1]) for x in pool):
            concern('unknown measurement group',where,line,group=group,literal=raw)
            return
        matching=[i for v,g,t,i in pool if v==val and
                  ((tags==t) if tags and tagged else (not t or len(tagged)<=1))]
        if not matching:
            concern('measurement group or condition mismatch',where,line,literal=raw,
                    group=group,condition=list(tags),available=[list(t) for t in sorted(tagged)],
                    candidate_sources=sorted({x[3] for x in pool}))
        else:
            checks.append(dict(where=where,literal=raw,condition=list(tags),group=group,
                               sources=sorted(set(matching)),binding='same observation'))
    for where,body in text.items():
        if where in positions:
            label,unit,_=positions[where]
            label=normalized(label).strip().casefold()
            selected=tuple(sorted(set(contexts.get(where) or ()))) or heading
            for record in records(body,unit,label,selected):assess(where,body,*record)
            continue
        for line in clauses(body):
            for segment in split_observations(line):
                for record in records(segment,inherited=heading):assess(where,segment,*record)
