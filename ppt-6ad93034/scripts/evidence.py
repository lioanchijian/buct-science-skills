# coding: utf-8
"""Conservative source locations and one-use glyph matching."""
import csv,io,re,json,unicodedata
def located(src,f):
    text=f.read_text(encoding='utf-8-sig')
    loc=src['loc'].strip()
    line=re.search(r'(?:\bline|\brow|\bL|第)\s*[:=#]?\s*(\d+)(?:\s*行)?',loc,re.I)
    if f.suffix.lower() in ('.csv','.tsv'):
        rows=list(csv.reader(io.StringIO(text),delimiter='\t' if f.suffix.lower()=='.tsv' else ','))
        if not rows:return None,'unverified'
        headers=rows[0]
        match=re.search(r'(?<![\w])([A-Z]{1,3})(\d+)\b',loc)
        column=src.get('column')
        group=src.get('group')
        cm=re.search(r'(?:\bcol(?:umn)?|列)\s*[:=]?\s*([^,;，]+)',loc,re.I)
        gm=re.search(r'(?:\bgroup|组别|组)\s*[:=]\s*([^,;，]+)',loc,re.I)
        if cm:column=cm[1].strip()
        if gm:group=gm[1].strip()
        idx=None
        if match and not line:
            idx=0
            for letter in match[1]:idx=idx*26+ord(letter)-64
            idx-=1
        if column is not None:
            fits=[i for i,h in enumerate(headers) if h.casefold()==str(column).casefold()]
            if len(fits)!=1 or (idx is not None and fits[0]!=idx):return None,'unverified'
            idx=fits[0]
        info=[(n,r) for n,r in enumerate(rows[1:],2) if len(r)==len(headers)]
        if line or match:info=[(n,r) for n,r in info if n==int(line[1] if line else match[2])]
        gcols=[j for j,h in enumerate(headers) if h.strip().lower() in ('group','condition','arm','组','组别','分组')]
        if not gcols:gcols=[0]
        if group is None:
            gs={r[j] for r in rows[1:] if len(r)==len(headers) for j in gcols if r[j] and re.search(r'(?<!\w)'+re.escape(r[j])+r'(?!\w)',loc,re.I)}
            if len(gs)>1:return None,'unverified'
            if gs:group=gs.pop()
        if not line and not match and group is None:return None,'unverified'
        if group is not None:info=[(n,r) for n,r in info if any(r[j].casefold()==str(group).casefold() for j in gcols)]
        if len(info)!=1:return None,'unverified'
        n,r=info[0]
        if idx is None:
            cols=[j for j,h in enumerate(headers) if h and re.search(r'(?<!\w)'+re.escape(h)+r'(?!\w)',loc,re.I)]
            if len(cols)==1:idx=cols[0]
        if idx is None:
            hits=[j for j,v in enumerate(r) if v.strip()==str(src['quote']).strip()]
            if len(hits)!=1:return None,'unverified'
            idx=hits[0]
        if not (0<=idx<len(r)):return None,'unverified'
        raw=r[idx]
        u=re.search(r'[\[(]([^()\[\]]+)[\])]\s*$',headers[idx])
        from claim_check import normalized,header_unit,observations,bind_unit
        units={normalized(r[j]).strip() for j,h in enumerate(headers)
               if h.strip().lower() in ('unit','units','单位') and r[j].strip()}
        declared=header_unit(headers[idx]) or (normalized(u[1]).strip() if u else '')
        if declared:units.add(declared)
        if len(units)>1:return None,'unit_conflict'
        unit=next(iter(units),'')
        if unit and src.get('unit') and normalized(src['unit']).strip()!=unit:return None,'unit_conflict'
        for key,_,observed in observations(raw):
            if bind_unit(key,observed,header_unit(unit)) is None:return None,'unit_conflict'
        if any(key[2] for key,_,_ in observations(raw)) and not header_unit(unit):
            # An exact CSV cell citation may not suppress the rate sign.
            if normalized(src['quote']).strip()!=normalized(raw).strip():return None,'unit_unverified'
        if src.get('unit') and not unit:return None,'unit_unverified'
        if unit:src['evidence_unit']=unit
        src['evidence_row']=n
        src['evidence_column']=headers[idx]
        src['evidence_group']=r[gcols[0]]
        return raw+(' '+unit if unit else ''),'cell'
    if f.suffix.lower()=='.json':
        if not loc.startswith('/'):return None,'unverified'
        try:
            value=json.loads(text)
            for part in loc[1:].split('/'):
                k=part.replace('~1','/').replace('~0','~')
                value=value[int(k)] if isinstance(value,list) else value[k]
            if isinstance(value,(str,int,float)):return str(value),'json_pointer'
        except (ValueError,KeyError,IndexError,TypeError):pass
        return None,'unverified'
    lines=text.splitlines()
    if line and 1<=int(line[1])<=len(lines):return lines[int(line[1])-1],'line'
    return None,'unverified'


from glyph_regions import match_glyphs
