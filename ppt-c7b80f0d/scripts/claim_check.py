"""Conservative number-to-quotation index. Lexical hits are not scientific verification."""
from decimal import Decimal, InvalidOperation
import re
import unicodedata

TOKEN=re.compile(r'(?:(?P<cmp><=|>=|[<>≤≥])|(?<![A-Za-z0-9_.]))[ \t]*(?P<num>[+\-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?)(?P<unit>[ \t]*[%‰]?)')
UNIT=re.compile(r'(?:[kcmμunpM]?mol|[kcmμunpM]?g|[cmμun]?L|[kcmμunp]?m(?:2|3)?|[mμunp]?s|[kM]?Pa|[kMGT]?Hz|[mμk]?V|[mμk]?A|[mμk]?W|[kMmμ]?Ω|°C|K|min|h)(?:\s*/\s*(?:[cmμun]?L|[kcmμunp]?m(?:2|3)?|kg|g|s|min|h))?(?![A-Za-z0-9/])')
CORRECTION=re.compile(r'\b(?:replac(?:e[sd]?|ing)|revis(?:e[sd]?|ion)|correction|corrected|instead of|erratum)\b|纠正|更正|替换|修订|勘误',re.I)


def normalized(text):
    return unicodedata.normalize("NFKC",str(text)).replace("−","-").replace("–"," ")


def observations(text,positions=False):
    value_text=normalized(text)
    for hit in TOKEN.finditer(value_text):
        try:
            value=Decimal(hit['num'].replace(',',''))
        except InvalidOperation:
            continue
        relation={'≤':'<=','≥':'>='}.get(hit['cmp'],hit['cmp'] or '')
        suffix=hit['unit'].strip()
        unit=UNIT.match(value_text,hit.end()) if not suffix else None
        name=re.sub(r'\s','',unit[0]) if unit else ''
        if not name and not suffix:
            tail=value_text[hit.end():]
            name=next((v for k,v in (('毫秒','ms'),('微秒','μs'),('秒','s'),('毫克','mg'),('微克','μg'),('克','g'))
                       if tail.startswith(k) and not tail[len(k):].lstrip().startswith(('/','每'))),'')
        row=((relation,value,suffix),hit[0].strip(),name)
        yield row+(hit.start(),) if positions else row


def numbers(text):
    for key,token,_ in observations(text):yield key,token


def header_unit(header):
    if not header:return ''
    text=normalized(header).strip()
    hit=re.search(r'[\[(]\s*([^\[\]()]+?)\s*[\])]\s*$',text)
    raw=(hit[1] if hit else text).strip()
    if raw in ('%','‰'):return raw
    return re.sub(r'\s+','',raw) if UNIT.fullmatch(raw) else ''


def bind_unit(key,unit,header):
    """Keep rate scales in the token. An explicit cell unit cannot override its header."""
    scale=key[2]
    if header and (scale or unit) and (scale or unit)!=header:return None
    if header in ('%','‰'):
        return (key[0],key[1],header),''
    return key,unit or header


def quantity(key,unit):
    # Only multiplicative conversions. Never convert a dose to a concentration.
    base={'g':('mass',0),'kg':('mass',3),'mg':('mass',-3),'μg':('mass',-6),'ng':('mass',-9),
          'L':('volume',0),'mL':('volume',-3),'μL':('volume',-6),'s':('time',0),'ms':('time',-3),
          'μs':('time',-6),'Pa':('pressure',0),'kPa':('pressure',3),'MPa':('pressure',6),
          'm':('length',0),'cm':('length',-2),'mm':('length',-3),'μm':('length',-6)}
    parts=unit.split('/')
    if not all(v in base for v in parts) or len(parts)>2 or key[2]:return None
    dims=tuple(base[v][0] for v in parts)
    scale=base[parts[0]][1]-(base[parts[1]][1] if len(parts)>1 else 0)
    return key[0],dims,key[1].scaleb(scale)


def inherit(text,unit):
    if not unit:return text
    text=normalized(text)
    def suffix(m):
        return m[0] if m['unit'].strip() or UNIT.match(text,m.end()) else m[0]+' '+unit+' '
    return TOKEN.sub(suffix,text)


def chart_values(chart):
    for i,row in enumerate(chart['series'],1):
        fmt=row.get('number_format') or 'General'
        is_pct='%' in re.sub(r'"[^"]*"|\\.', '', fmt.split(';')[0])
        for j,value in enumerate(row['values'],1):
            if value is None: continue
            amount=Decimal(str(value))
            if is_pct: amount*=100
            yield f'series[{i}].point[{j}]',format(amount,'f')+('%' if is_pct else ' '+header_unit(chart.get('unit')))


def cell_rows(obj):
    return obj.get('table_cells') or [r.split(' | ') for r in obj.get('text','').splitlines()]


def inherited_unit(obj,rows,i,j):
    # A unit on a merged top-level header applies to every column under its span.
    for y in range(i-1,-1,-1):
        row,col=y,j
        for a,b,c,d in obj.get('table_grid',{}).get('merges',[]):
            if a<=y<=c and b<=j<=d:
                row,col=a,b
                break
        if col<len(rows[row]):
            unit=header_unit(rows[row][col])
            if unit:return unit
    return ''


def locations(pg):
    positions={}
    def walk(shapes,prefix):
        for obj in shapes:
            loc=f"{prefix}[{obj['id']}]"
            if 'table_grid' in obj:
                rows=cell_rows(obj)
                for i,row in enumerate(rows):
                    for j,cell in enumerate(row):
                        positions[loc+f'.cell[{i},{j}]']=(row[0] if j else '',inherited_unit(obj,rows,i,j),cell)
            if 'chart_content' in obj:
                c=obj['chart_content']
                for i,ser in enumerate(c['series'],1):
                    for j,v in enumerate(c.get('categories',[]),1):
                        positions[loc+f'.series[{i}].point[{j}]']=(str(v),header_unit(c.get('unit')),'')
            if obj.get('group'):walk(obj['group'],loc+'.member')
    walk(pg['shapes'],'shape')
    return positions


def display_text(pg):
    yield 'claim',pg['claim']
    citations={s['file'].replace('\\','/').split('/')[-1]+' · '+s['loc'] for s in pg['sources']}
    yield 'notes','\n'.join(s for s in pg.get('notes','').splitlines() if s.strip() not in citations)
    def walk(shapes,prefix='shape'):
        for obj in shapes:
            loc=f"{prefix}[{obj['id']}]"
            if not obj.get('kind','').startswith(('SLIDE_NUMBER','DATE','FOOTER')):
                if 'table_grid' in obj:
                    cells=cell_rows(obj)
                    for i,row in enumerate(cells):
                        for j,cell in enumerate(row):
                            u=inherited_unit(obj,cells,i,j)
                            yield loc+f'.cell[{i},{j}]',inherit(cell,u)
                else:yield loc,obj.get('text','')
            if 'chart_content' in obj:
                spec=obj['chart_content']
                yield loc+'.title',spec.get('title') or ''
                if header_unit(spec.get('x_title')):
                    for j,cat in enumerate(spec.get('categories',[]),1):
                        yield loc+f'.category[{j}]',inherit(str(cat),header_unit(spec.get('x_title')))
                for key,value in chart_values(spec): yield loc+'.'+key,value
            if obj.get('group'): yield from walk(obj['group'],loc+'.member')
    yield from walk(pg['shapes'])



# A plain-text association must be local. Never assign the last group in
# an arbitrary paragraph to every observation on the page.
LINK=r'(?:\s*(?:[:=]|为|是|耗时|用时|测得|达到|约为|均值为)|\s+(?:took|was|is|measured|yielded|averaged|reached|weighed|weighs))?\s*'
GROUP=re.compile(r'(?<![A-Za-z0-9_])((?:(?:group|arm|cohort|sample)\s+[A-Za-z][\w-]*|[A-Za-z][\w-]*\s+group|[\u4e00-\u9fffA-Za-z]{1,10}组))'+LINK+r'$',re.I)
NAMED=re.compile(r'(?<![\w-])([a-z][\w-]{1,30})(?:\s+(?:took|was|were|is|are|yielded|averaged|measured|reached|weighed|weighs)|\s*[:=])\s*$',re.I)
GENERIC={'result','value','mean','total','median','sd','se','duration','time','range','dose','mass','n','trial','p','rate','average','count','baseline','after','before','day',
         'difference','interval','estimate','temperature','pressure','distance','volume','latency','speed',
         'value','it','this','that','there','which','each','data','readings','minimum','maximum','sample'}

def local_group(prefix,known=()):
    tail=prefix[-120:]
    # Match a verified group literally. Keep short Latin identifiers separate.
    for group in known:
        left=r'(?<![A-Za-z0-9_])' if group.isascii() else ''
        if re.search(left+re.escape(group)+LINK+'$',tail,re.I):
            return group
    hit=GROUP.search(tail) or NAMED.search(tail)
    if hit and hit[1].casefold() not in GENERIC:return hit[1].casefold()
    return ''

def group_index(sources):
    verified={normalized(s['evidence_group']).strip().casefold() for s in sources
              if s.get('quote_check')=='matched' and s.get('evidence_group')}
    verified.discard('')
    known=sorted(verified,key=lambda s:(-len(s),s))
    index={}
    for i,ref in enumerate(sources,1):
        if ref.get('quote_check')!='matched':continue
        quote=normalized(ref.get('quote',''))
        explicit=normalized(ref.get('evidence_group','')).strip().casefold()
        for key,token,unit,start in observations(quote,True):
            group=explicit or local_group(quote[:start],known)
            if not group:continue
            bound=bind_unit(key,unit,header_unit(ref.get('evidence_unit')))
            if bound is None:continue
            key,unit=bound
            index.setdefault(group,[]).append((i,key,unit))
    return index

def prose_links(text,groups):
    if not groups:return {}
    text=normalized(text)
    ordered=sorted(groups,key=lambda s:(-len(s),s))
    result={}
    for key,token,unit,pos in observations(text,True):
        group=local_group(text[:pos],ordered)
        if group not in groups:continue
        measure=quantity(key,unit)
        matches=[i for i,k,u in groups[group] if (k==key and (not unit or u==unit)) or
                 (measure is not None and measure==quantity(k,u))]
        # Require evidence for a competing assignment. A novel value or
        # a missing unit is already handled by the main number index.
        peer=[g for g,items in groups.items() if g!=group and any(
            (k==key and (not unit or u==unit)) or (measure is not None and quantity(k,u)==measure)
            for _,k,u in items)]
        if matches or peer:
            result[pos]=dict(group=group,offset=pos,matching_sources=sorted(set(matches)),other_groups=sorted(peer))
    return result

def inspect_page(pg):
    mapping={}
    units={}
    physical={}
    for i,s in enumerate(pg['sources'],1):
        if s.get('quote_check')!='matched': continue
        for key,token,unit in observations(s.get('quote','')):
            bound=bind_unit(key,unit,header_unit(s.get('evidence_unit')))
            if bound is None:continue
            key,unit=bound
            q=quantity(key,unit)
            if q:physical.setdefault(q,[]).append((i,unit,bool(CORRECTION.search(s['quote']))))
            mapping.setdefault(key,{})[i]=bool(CORRECTION.search(s['quote']))
            if unit:units.setdefault(key,{}).setdefault(unit,set()).add(i)
    positions=locations(pg)
    groups={i:normalized(s['evidence_group']).strip() for i,s in enumerate(pg['sources'],1)
            if s.get('evidence_group') and s.get('quote_check')=='matched'}
    entries={}
    labels=group_index(pg['sources'])
    for target,text in display_text(pg):
        links=prose_links(text,labels) if target not in positions else {}
        for key,token,unit,offset in observations(text,True):
            found=mapping.get(key,{})
            state='check_context' if any(found.values()) else 'quote_token' if found else 'unlinked'
            record=entries.setdefault(key,dict(literal=token,where=[],source_numbers=list(found),state=state))
            if unit:
                source_units=units.get(key,{})
                matches=sorted(source_units.get(unit,()))
                record.setdefault('unit_checks',[]).append(dict(where=target,displayed=unit,
                    quoted=sorted(source_units),matching_sources=matches))
                equivalents=physical.get(quantity(key,unit),[])
                if not matches and equivalents and not any(v[2] for v in equivalents):
                    if record['state']=='unlinked':record['state']='quote_token'
                    record['source_numbers']=sorted(set(record['source_numbers'])|{v[0] for v in equivalents})
                    if 'unit_review' not in record:record['unit_review']='converted'
                elif found and not matches:
                    record['state']='check_context'
                    record['unit_review']='unit_mismatch' if source_units else 'unit_not_in_quote'
            group,header,cell=positions.get(target,('','',''))
            if bind_unit(key,unit,header) is None:
                record['state']='check_context'
                record['unit_review']='cell_header_conflict'
            group=normalized(group).strip()
            if group and group in groups.values():
                allowed={i for i,v in groups.items() if v==group}
                linked=set(found)
                if unit:
                    linked=set(units.get(key,{}).get(unit,()))
                    linked.update(i for i,u,c in physical.get(quantity(key,unit),[]) if not c)
                record.setdefault('group_checks',[]).append(dict(where=target,group=group,
                       matching_sources=sorted(linked&allowed)))
                if not linked&allowed:
                    record['state']='check_context'
                    record['group_review']='row_group_conflict'
            if offset in links:
                association=links[offset]
                record.setdefault('prose_checks',[]).append(dict(where=target,**association))
                if not association['matching_sources']:
                    record['state']='check_context'
                    record['group_review']='prose_group_conflict'
            if target not in record['where']: record['where'].append(target)
    return list(entries.values())


def attach(pages):
    from statement_check import review
    for pg in pages:
        pg['number_review']=inspect_page(pg)
        pg['statement_review']=review(pg)
    rows=[row for page in pages for row in page['number_review']]
    return dict(total=len(rows),unlinked=sum(r['state']=='unlinked' for r in rows),
                check_context=sum(r['state']=='check_context' for r in rows),
                unit_review=sum('unit_review' in r for r in rows),
                scope="Check explicit units in matched quotes. Simple header units and metric conversions included. Review group attribution and complex units.")
