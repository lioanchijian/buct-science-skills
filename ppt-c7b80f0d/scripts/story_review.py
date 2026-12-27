"""A per-page reading aid. Advisory only; no generated claims or quotations."""
import re
from claim_check import display_text, normalized

def compact(value):
    return re.sub(r'[\W_]+','',normalized(value or '').casefold())

def review(pages,request):
    elapsed=0
    seen={}
    rows=[]
    for i,pg in enumerate(pages,1):
        title=request['pages'][i-1].get('title','')
        secs=pg.get('seconds',0)
        if not isinstance(secs,(int,float)):secs=0
        pieces=dict(display_text(pg))
        notes=pieces.get('notes','')
        visible=[v for k,v in pieces.items() if k not in ('claim','notes') and isinstance(v,str) and compact(v)]
        claim=pg.get('claim','')
        key=compact(claim)
        alerts=[]
        if not key:alerts.append('State one supported claim')
        elif key in seen:alerts.append('Claim repeated from page '+str(seen[key])+'. Explain the new evidence or cut repetition.')
        else:seen[key]=i
        if not compact(notes):alerts.append('Supply a speaking cue and transition')
        elif compact(notes) in {compact(x) for x in [title,claim,*visible,' '.join(visible)]}:
            alerts.append('Notes repeat the slide. Explain the comparison, limitation or transition.')
        units=len(re.findall(r'[\u3400-\u9fff]|[a-zA-Z0-9]+',notes))
        if seconds_overload(units,secs):alerts.append('Rehearse this passage or shorten the notes')
        refs=[dict(file=r.get('file'),loc=r.get('loc'),supports=r.get('supports'),match=r.get('quote_check'))
              for r in pg.get('sources',[])]
        if not refs or any(x['match']!='matched' for x in refs):
            alerts.append('Verify the cited page, figure or table against the paper')
        limits=pg.get('uncertainty') or request['pages'][i-1].get('uncertainty')
        if not limits:alerts.append('Check assumptions, uncertainty and scope')
        for issue in pg.get('statement_review',{}).get('issues',[]):
            alerts.append(issue['code']+' at '+issue['where']+' — '+issue['text'])
        for value in pg.get('number_review',[]):
            if value.get('state')!='quote_token':
                alerts.append('Check '+str(value['literal'])+' at '+', '.join(value['where']))
        rows.append(dict(page=i,role=pg.get('role'),start_s=elapsed,end_s=elapsed+secs,title=title,
                         claim=claim,limitations=limits,evidence=refs,notes_units=units,
                         next_claim=pages[i].get('claim') if i<len(pages) else None,review=alerts))
        elapsed+=secs
    return dict(audience=request.get('audience'),duration_s=elapsed,budget_s=request.get('budget_s'),
                scope='Advisory. Rehearse timing; check the central contribution and strongest contrary result in the paper.',
                pages=rows)

def seconds_overload(units,seconds):
    # Rough triage only. One CJK character or one ASCII word counts as one unit.
    return seconds>0 and units>seconds*5
