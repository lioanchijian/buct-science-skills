"""Conservative checks for local group, condition, comparison and causal wording.
A matched quotation alone does not authorize generalizing across settings.
"""
from collections import defaultdict
from paired_evidence import numeric_tags, joint_review, split_observations
import re
from claim_check import normalized, observations, group_index, local_group, display_text, locations, quantity, header_unit, bind_unit, cell_rows


CLAUSES=re.compile(r'[\n;；。]+|(?<!\d)\.(?=\s|$)|(?<=\d)\.(?=\s+[A-Z])')
CONDITION=re.compile(
    r'\b(?:(cold|warm|hot)[ -]+(?:cache|start|run|state|trial|condition)s?|'
    r'((?:low|high|medium|light|heavy|full|peak|normal|reduced|increased|no)[ -]+(?:load|stress|humidity|temperature|pressure|dose|power|intensity|light|noise|speed|resolution|traffic|demand))|'
    r'((?:initial|final|first|second|third|last|early|late|pre|post)[ -]+(?:phase|visit|round|stage|session|treatment|intervention|run))|'
    r'((?:phase|stage|session|visit|round|condition|run)\s+[a-z0-9]+(?=\b))|'
    r'((?:before|after)[ -]+(?:the[ -]+)?(?:intervention|treatment|training|exposure|adjustment|calibration)))\b|'
    r'(冷启动|热启动|冷缓存|热缓存|高负载|低负载|高温|低温|高压|低压|高剂量|低剂量|干预前|干预后|治疗前|治疗后|训练前|训练后|第[一二三四五六七八九十0-9]+阶段)',re.I)
CAUSE=re.compile(r'\b(?:causes?|caused|causing|led to|leads? to|causal(?:ly|ity)?|causation|due to|attributable to|resulted in|results? from|resulted from|driven by|gave rise to|gives? rise to|brought about|owing to|triggered by)\b|导致|致使|造成|因果(?:关系|效应)?|归因于|引起了?|所致',re.I)
NEGATED=re.compile(r'\b(?:cannot|can.t|doesn.t|didn.t|does not|do not|did not|not|never|no|without|unable to|insufficient to|could not|cannot be)\b|(?:不能|并非|并未|未能|没有|不存在|不足以|不代表|无法|不等于|不支持|不意味着|不一定)',re.I)
COMPARE=r'(?:\s+(?:was|is|were|are|ran|runs|performed))?\s*(?:(?:significantly|slightly|much)\s+)?(faster|slower|higher|lower|larger|smaller|heavier|lighter|更快|更慢|更高|更低|更大|更小|更重|更轻)(?![a-z])'


def conditions(text):
    keys=[]
    for m in CONDITION.finditer(normalized(text).casefold()):
        s=next(x for x in m.groups() if x)
        if m[4] and not re.fullmatch(r'(?:phase|stage|session|visit|round|condition|run)\s+(?:[a-z]|\d+|[ivx]+)',s):continue
        s=re.sub(r'[\s-]+',' ',s).replace(' the ',' ')
        if s not in keys:keys.append(s)
    return keys


def clauses(text):
    return [v.strip() for v in CLAUSES.split(normalized(text)) if v.strip()]


def canon(s):
    return re.sub(r'\s+',' ',s).casefold().strip(' .。')


def causal_assertion(line):
    if line.rstrip().endswith(('?','？')):return False
    for part in re.split(r'\b(?:but|however|yet|and|although|while)\b|[，,]|但(?:是)?|然而|并且|且|而是',line,flags=re.I):
        for hit in CAUSE.finditer(part):
            prefix=part[:hit.start()]
            negative=next(reversed(list(NEGATED.finditer(prefix[-70:]))),None)
            if negative:
                tail=prefix[-70:][negative.end():].strip()
                if not re.search(r'\b(?:is|was|were|are|had|has|made|included|occurred|observed|showed)\b',tail,re.I):continue
            if re.fullmatch(r'causal(?:ity|ly)?|causation|因果(?:关系|效应)?',hit[0],re.I):
                after=part[hit.end():].strip()
                if re.match(r'(?:(?:relationship|effect|link|association|mechanism|interpretation|inference|claim)s?\s+)?'
                            r'(?:(?:is|was|are|were|remains?)\s+)?(?:cannot|can.t|not\b|unknown|unproven|'
                            r'uncertain|unclear|unsupported|unresolved|undetermined|unestablished|inconclusive|'
                            r'has not|have not|could not)|(?:尚未|尚不|未获|无法|不能|未能|不明|不确定|仍需|有待)',after,re.I):continue
            if re.search(r'\b(?:whether|potential|possible|cannot establish|to test if)\s*$',prefix,re.I):continue
            if re.search(r'\b(?:a|the|root|possible|underlying)\s*$',prefix,re.I) and hit[0].casefold()=='cause':continue
            return True
    return False


def value(key,unit):
    if key[0]:return None
    q=quantity(key,unit)
    if q:return q[1],q[2]
    return (unit or key[2],),key[1]


def points(line,names,explicit='',unit=''):
    for key,raw,u,at in observations(line,True):
        group=explicit or local_group(line[:at],names)
        if not group or group not in names:continue
        bound=bind_unit(key,u,unit)
        measure=value(*bound) if bound else None
        if not measure:continue
        left=re.split(r'[,，]|\b(?:and|while|whereas|but)\b',line[:at],flags=re.I)[-1]
        right=re.split(r'[,，]|\b(?:and|while|whereas|but)\b',line[at:],maxsplit=1,flags=re.I)[0]
        context=conditions(left+right) or conditions(line)
        yield group,measure,context,raw


def review(pg):
    named=group_index(pg['sources'])
    names=sorted(named,key=lambda g:(-len(g),g))
    known=defaultdict(list)
    ranking=defaultdict(list)
    causes=set()
    for i,ref in enumerate(pg['sources'],1):
        if ref.get('quote_check')!='matched':continue
        for phrase in clauses(ref.get('quote','')):
            if causal_assertion(phrase):causes.add(canon(phrase))
            explicit=normalized(ref.get('evidence_group','')).strip().casefold()
            for group,measure,scope,_ in points(phrase,names,explicit,header_unit(ref.get('evidence_unit'))):
                known[group].append((measure,scope,i))
            for segment in split_observations(phrase):
                tags=set(numeric_tags(segment).values())
                for group,measure,scope,_ in points(segment,names,explicit,header_unit(ref.get('evidence_unit'))):
                    ranking[group].append((measure,sorted(tags|set(scope)),i))
    titles={'shape[%s]'%s['id'] for s in pg['shapes'] if str(s.get('kind','')).startswith(('TITLE','CENTER_TITLE'))}
    text=dict(display_text(pg))
    title_conditions=conditions(' '.join(text.get(t,'') for t in titles))
    title_scope=sorted(set(title_conditions)|set(numeric_tags(' '.join(text.get(t,'') for t in sorted(titles))).values()))
    exclude=locations(pg)
    contexts={}
    cell_settings={}
    def settings(s):
        return set(conditions(s))|set(numeric_tags(s,True).values())
    def native(shapes,prefix='shape'):
        for obj in shapes:
            loc=prefix+'['+str(obj['id'])+']'
            if obj.get('group'):native(obj['group'],loc+'.member')
            if 'table_grid' in obj:
                rows=cell_rows(obj)
                for i,row in enumerate(rows):
                    for j in range(1,len(row)):
                        # A column label or its merged parent can be more specific than the page title.
                        for y in range(i-1,-1,-1):
                            a,b=y,j
                            for start,left,end,right in obj['table_grid'].get('merges',[]):
                                if start<=y<=end and left<=j<=right:
                                    a,b=start,left
                                    break
                            if b>=len(rows[a]):continue
                            cell=loc+f'.cell[{i},{j}]'
                            context=conditions(rows[a][b])
                            tags=settings(rows[a][b]) if a==0 or header_unit(rows[a][b]) else set(context)
                            if tags and cell not in cell_settings:
                                cell_settings[cell]=tags|settings(row[0])
                            if context:
                                contexts[loc+f'.cell[{i},{j}]']=context
                                break
            chart=obj.get('chart_content')
            if chart:
                for i,s in enumerate(chart['series'],1):
                    ctx=conditions(s.get('name','')) or conditions(chart.get('title',''))
                    for j in range(1,len(chart.get('categories',[]))+1):
                        contexts[loc+f'.series[{i}].point[{j}]']=ctx
                        cell_settings[loc+f'.series[{i}].point[{j}]']=(settings(s.get('name','')) or
                            settings(chart.get('title','')))|settings(chart['categories'][j-1])
    native(pg['shapes'])
    issues=[]
    checks=[]
    def concern(code,where,line,**details):
        issues.append(dict(code=code,where=where,text=line[:180],**details))
    joint_review(pg,text,exclude,titles,names,cell_settings,conditions,clauses,concern,checks)
    for where,body in text.items():
        if where in exclude:
            label,unit,_=exclude[where]
            name=normalized(label).strip().casefold()
            if name not in known:continue
            selected=contexts.get(where) or title_conditions
            for key,raw,u in observations(body):
                bound=bind_unit(key,u,unit)
                measure=value(*bound) if bound else None
                if not measure:continue
                possible=[(m,c,i) for m,c,i in known[name] if m[0]==measure[0]]
                if not possible:continue
                tags={tuple(c) for m,c,i in possible if c}
                matches=[i for m,c,i in possible if m==measure and
                         (not tags or (selected==c if selected else len(tags)==1))]
                if not matches:
                    concern('native group or condition mismatch',where,body,group=name,
                            condition=selected,available=[list(c) for c in sorted(tags)],literal=raw)
                else:
                    checks.append(dict(where=where,group=name,condition=selected,literal=raw,sources=matches))
            continue
        for line in clauses(body):
            if causal_assertion(line) and canon(line) not in causes:
                concern('unsupported causal inference',where,line)
            for group,measure,local,literal in points(line,names):
                possible=[(m,c,i) for m,c,i in known[group] if m[0]==measure[0]]
                tagged={c[0] for m,c,i in possible if len(c)==1}
                if not tagged:continue
                selected=local or title_conditions
                matching=[i for m,c,i in possible if m==measure and c==selected and len(selected)==1]
                if len(selected)==1 and matching:
                    checks.append(dict(where=where,group=group,condition=selected[0],literal=literal,sources=matching))
                elif selected or len(tagged)>1:
                    concern('condition or group mismatch',where,line,group=group,condition=selected,
                            available=sorted(tagged),literal=literal)
            if line.endswith(('?','？')):continue
            for group in names:
                lead=r'(?<![a-z0-9_])' if group.isascii() else ''
                hit=re.search(lead+re.escape(group)+COMPARE,line,re.I)
                if not hit:continue
                word=hit[1].casefold()
                scope=sorted(set(conditions(line))|set(numeric_tags(line).values())) or title_scope
                if len([s for s in scope if ':' not in s])>1:
                    concern('ambiguous title comparison',where,line)
                    continue
                time_only=word in ('faster','slower','更快','更慢')
                smaller=word in ('faster','lower','smaller','lighter','更快','更低','更小','更轻')
                paired={}
                for name,vals in ranking.items():
                    for (dim,v),context,j in vals:
                        if time_only and dim!=('time',):continue
                        if word in ('heavier','lighter','更重','更轻') and dim!=('mass',):continue
                        if scope and context!=scope:continue
                        paired.setdefault((dim,tuple(context)),{}).setdefault(name,{}).setdefault(v,[]).append(j)
                after=line[hit.end():]
                explicit_peer=re.match(r'\s+than\b',after,re.I)
                others=[n for n in names if n!=group]
                peers=[n for n in others if re.match(r'\s+than\s+'+re.escape(n)+r'(?![\w-])',after,re.I)] if explicit_peer else others
                options=[]
                for (dim,ctx),series in paired.items():
                    if group not in series:continue
                    for peer in peers:
                        if peer in series:options.append((peer,series[group],series[peer],ctx))
                if len(options)!=1 or any(len(v)!=1 for v in options[0][1:3]):
                    concern('ambiguous title comparison',where,line,group=group,condition=scope)
                    continue
                peer,first,second,ctx=options[0]
                a,b=next(iter(first)),next(iter(second))
                if not (a<b if smaller else a>b):
                    concern('title comparison conflicts with measurements',where,line,group=group,other=peer,
                            displayed=word,sources=sorted(set(first[a]+second[b])))
                else:
                    checks.append(dict(where=where,comparison=word,group=group,other=peer,
                                       condition=list(ctx),sources=sorted(set(first[a]+second[b]))))
    return dict(checks=checks,issues=issues)
