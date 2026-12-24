"""Conservative number-to-quotation index. Lexical hits are not scientific verification."""
from decimal import Decimal, InvalidOperation
import re
import unicodedata

TOKEN=re.compile(r'(?:(?P<cmp><=|>=|[<>≤≥])|(?<![A-Za-z0-9_.]))[ \t]*(?P<num>[+\-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?)(?P<unit>[ \t]*[%‰]?)')
UNIT=re.compile(r'(?:[kcmμunpM]?mol|[kcmμunpM]?g|[cmμun]?L|[kcmμunp]?m(?:2|3)?|[mμunp]?s|[kM]?Pa|[kMGT]?Hz|[mμk]?V|[mμk]?A|[mμk]?W|°C|K|min|h)(?:\s*/\s*(?:[cmμun]?L|[kcmμunp]?m(?:2|3)?|kg|g|s|min|h))?(?![A-Za-z0-9/])')
CORRECTION=re.compile(r'\b(?:replac(?:e[sd]?|ing)|revis(?:e[sd]?|ion)|correction|corrected|instead of|erratum)\b|纠正|更正|替换|修订|勘误',re.I)


def normalized(text):
    return unicodedata.normalize("NFKC",str(text)).replace("−","-").replace("–"," ")


def observations(text):
    value_text=normalized(text)
    for hit in TOKEN.finditer(value_text):
        try:
            value=Decimal(hit['num'].replace(',',''))
        except InvalidOperation:
            continue
        relation={'≤':'<=','≥':'>='}.get(hit['cmp'],hit['cmp'] or '')
        suffix=hit['unit'].strip()
        unit=UNIT.match(value_text,hit.end()) if not suffix else None
        yield (relation,value,suffix),hit[0].strip(),re.sub(r'\s','',unit[0]) if unit else ''


def numbers(text):
    for key,token,_ in observations(text):yield key,token


def chart_values(chart):
    for i,row in enumerate(chart['series'],1):
        fmt=row.get('number_format') or 'General'
        is_pct='%' in re.sub(r'"[^"]*"|\\.', '', fmt.split(';')[0])
        for j,value in enumerate(row['values'],1):
            if value is None: continue
            amount=Decimal(str(value))
            if is_pct: amount*=100
            yield f'series[{i}].point[{j}]',format(amount,'f')+('%' if is_pct else '')


def display_text(pg):
    yield 'claim',pg['claim']
    citations={s['file'].replace('\\','/').split('/')[-1]+' · '+s['loc'] for s in pg['sources']}
    yield 'notes','\n'.join(s for s in pg.get('notes','').splitlines() if s.strip() not in citations)
    def walk(shapes,prefix='shape'):
        for obj in shapes:
            loc=f"{prefix}[{obj['id']}]"
            if not obj.get('kind','').startswith(('SLIDE_NUMBER','DATE','FOOTER')):
                yield loc,obj.get('text','')
            if 'chart_content' in obj:
                spec=obj['chart_content']
                yield loc+'.title',spec.get('title') or ''
                for key,value in chart_values(spec): yield loc+'.'+key,value
            if obj.get('group'): yield from walk(obj['group'],loc+'.member')
    yield from walk(pg['shapes'])


def inspect_page(pg):
    mapping={}
    units={}
    for i,s in enumerate(pg['sources'],1):
        if s.get('quote_check')!='matched': continue
        for key,token,unit in observations(s.get('quote','')):
            mapping.setdefault(key,{})[i]=bool(CORRECTION.search(s['quote']))
            if unit:units.setdefault(key,{}).setdefault(unit,set()).add(i)
    entries={}
    for target,text in display_text(pg):
        for key,token,unit in observations(text):
            found=mapping.get(key,{})
            state='check_context' if any(found.values()) else 'quote_token' if found else 'unlinked'
            record=entries.setdefault(key,dict(literal=token,where=[],source_numbers=list(found),state=state))
            if unit:
                source_units=units.get(key,{})
                matches=sorted(source_units.get(unit,()))
                record.setdefault('unit_checks',[]).append(dict(where=target,displayed=unit,
                    quoted=sorted(source_units),matching_sources=matches))
                if found and not matches:
                    record['state']='check_context'
                    record['unit_review']='unit_mismatch' if source_units else 'unit_not_in_quote'
            if target not in record['where']: record['where'].append(target)
    return list(entries.values())


def attach(pages):
    for pg in pages:
        pg['number_review']=inspect_page(pg)
    rows=[row for page in pages for row in page['number_review']]
    return dict(total=len(rows),unlinked=sum(r['state']=='unlinked' for r in rows),
                check_context=sum(r['state']=='check_context' for r in rows),
                unit_review=sum('unit_review' in r for r in rows),
                scope="Check explicit units in matched quotes. Axis/header units, conversions and group attribution require review.")
