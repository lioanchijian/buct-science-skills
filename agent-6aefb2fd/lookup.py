"""An explicit, row-preserving lookup from one dictionary table. No implicit casts."""
import hashlib, json
from source import signature, cell


def content_id(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,separators=(',',':'),
                          sort_keys=True,allow_nan=False).encode('utf8')).hexdigest()


def align(left,right,rule):
    on=rule.get('on')
    take=rule.get('take')
    mode=rule.get('cardinality','many_to_one')
    missing=rule.get('unmatched','error')
    if mode not in ('many_to_one','one_to_one') or missing not in ('error','keep'):
        raise ValueError('specify one_to_one or many_to_one and unmatched=error or keep')
    if not left or not right or not isinstance(on,dict) or not on or not isinstance(take,dict) or not take:
        raise ValueError('lookup requires nonempty inputs, on and take')
    if any(not isinstance(k,str) or not k.strip() for m in [on,take] for k in [*m,*m.values()]):
        raise ValueError('lookup fields must have nonempty names')
    if (not set(on)<=set(left[0]) or not (set(on.values())|set(take))<=set(right[0]) or
            len(set(on.values()))!=len(on) or set(take.values())&set(left[0]) or len(set(take.values()))!=len(take)):
        raise ValueError('lookup missing field or column collision')
    def key(row,fields):
        parts=[row[f] for f in fields]
        return None if any(not cell(v).strip() for v in parts) else signature(parts)
    index={}
    for j,row in enumerate(right,1):
        tag=key(row,on.values())
        if tag is None or tag in index: raise ValueError('blank or duplicate lookup key at right row '+str(j))
        index[tag]=j
    joined=[]
    positions=[]
    unmatched=[]
    seen=set()
    for i,row in enumerate(left,1):
        tag=key(row,on)
        if tag is not None and mode=='one_to_one' and tag in seen:
            raise ValueError('duplicate left key at row '+str(i))
        seen.add(tag)
        pos=index.get(tag)
        positions.append(pos)
        if pos is None: unmatched.append(i)
        added={dest:right[pos-1][src] if pos is not None else None for src,dest in take.items()}
        joined.append(dict(row,**added))
    if unmatched and missing=='error':
        raise ValueError('unmatched left keys at rows '+str(unmatched[:10])+'; verify types, blanks and leading zeros')
    return joined,dict(on=on,take=take,cardinality=mode,unmatched_policy=missing,
                       left_rows=len(left),right_rows=len(right),joined_rows=len(joined),
                       right_row_per_left=positions,unmatched_left=unmatched,
                       unused_right=sorted(set(index.values())-set(positions)),
                       joined_sha256=content_id(joined))
