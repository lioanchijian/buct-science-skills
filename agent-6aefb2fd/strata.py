"""Descriptive selection and pooling diagnostics. The row denominators include excluded observations."""
from collections import Counter, defaultdict
from charts import _pearson


def describe(decisions,points,has_x):
    raw=defaultdict(list)
    kept=defaultdict(list)
    unknown=[]
    for d in decisions:
        if d['group'].strip(): raw[d['group']].append(d)
        else: unknown.append(d['index'])
    for p in points:
        kept[p['group']].append(p)
    def corr(rows):
        if not has_x or len(rows)<3: return None
        return _pearson([r['x'] for r in rows],[r['y'] for r in rows])
    groups=[]
    for key in sorted(raw):
        rows=raw[key]
        projected=kept[key]
        excluded=[r['index'] for r in rows if r['action']=='exclude']
        if len(projected)+len(excluded)!=len(rows): raise ValueError('inconsistent group loss denominator')
        issues=Counter(k for r in rows for k in r['issues'])
        groups.append(dict(group=key,total=len(rows),kept=len(projected),excluded_rows=excluded,
                           missing_response=issues['y:missing'],invalid_response=issues['y:invalid'],
                           issue_counts=dict(issues),loss_fraction=len(excluded)/len(rows),
                           pearson_r=corr(projected)))
    gaps=[g['loss_fraction'] for g in groups]
    pooled=corr(points)
    def direction(r):
        if r is None: return None
        return 0 if abs(r)<=1e-12 else 1 if r>0 else -1
    signs=[direction(g['pearson_r']) for g in groups]
    overall=direction(pooled)
    evaluable=len(groups)>1 and overall is not None and None not in signs
    reversal=bool(evaluable and overall and all(sign==-overall for sign in signs))
    return dict(groups=groups,unknown_group_rows=unknown,pooled_r=pooled,
                loss_gap_pp=100*(max(gaps)-min(gaps)) if len(gaps)>1 else None,
                evaluable=evaluable,reversal=reversal,
                rule='At least three retained pairs with variation in every group and overall. Absolute correlations <= 1e-12 have zero direction.')


def explain(s,fmt):
    text=['','## Selection by observed group','']
    for g in s['groups']:
        text.append(f"- {g['group']} retained {g['kept']}/{g['total']} rows. "
                    f"Excluded {fmt(100*g['loss_fraction'])}%. Missing responses {g['missing_response']}, "
                    f"invalid responses {g['invalid_response']}.")
    if s['unknown_group_rows']:
        text.append(f"Rows without an observed group: {len(s['unknown_group_rows'])}. "
                    "They are counted separately from the group denominators.")
    if s['loss_gap_pp'] is not None:
        text.append(f"Largest minus smallest exclusion rate = {fmt(s['loss_gap_pp'])} percentage points. "
                    "Inspect selection rules and missingness before generalizing the contrast.")
    if s['pooled_r'] is not None and len(s['groups'])>1:
        text.append(f"Pooled Pearson r = {fmt(s['pooled_r'])} among retained pairs.")
        if s['reversal']:
            text.append("The pooled association has the opposite sign to every within-group association. "
                        "Report the strata separately. Check group composition and sampling before drawing conclusions.")
        elif not s['evaluable']:
            text.append("A within-group comparison is unavailable for at least one stratum. Check size and variation.")
    return text
