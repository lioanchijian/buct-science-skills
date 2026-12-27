"""Resolve old numeric tokens only for independently sourced and protected native observations."""
from collections import Counter,defaultdict
from pathlib import Path
import hashlib,re,shutil
from claim_check import display_text,numbers,locations,normalized,observations,quantity
from deck import Presentation,slideinfo,digest,render


from contextlib import contextmanager
from contextvars import ContextVar

_reference=ContextVar('reference_render',default=None)


@contextmanager
def reference_session():
    """One workflow may reuse its own original PDF. Never reuse a decision or a disk manifest."""
    token=_reference.set({})
    try:yield
    finally:_reference.reset(token)


def original_render(ref,folder,old,source_hash,office):
    from deck import inspect_export
    from runtime_budget import environment,record
    if digest(ref)!=source_hash:raise ValueError('copied original changed')
    memo=_reference.get()
    key=(source_hash,office,environment())
    if memo and memo.get('key')==key:
        root=memo['folder']
        if (digest(root/'talk.pptx')!=source_hash or digest(root/'talk.pdf')!=memo['pdf'] or
                any(digest(root/name)!=h for name,h in memo['png'])):
            raise ValueError('original render changed during handoff')
        path=folder/'talk.pdf'
        shutil.copyfile(root/'talk.pdf',path)
        # Recreate page images from the actual PDF and compare to the first export.
        proof=inspect_export(path,folder,old,office)
        if (proof['sha256']!=memo['pdf'] or proof['deck_sha256']!=source_hash or
                [(p['png'],p['sha256']) for p in proof['pages']]!=memo['png']):
            raise ValueError('original PDF replay differs')
        record('reference.rechecked',source=source_hash,pdf=proof['sha256'])
        return proof
    proof=render(ref,folder,old)
    if memo is not None and proof['state']=='exported' and proof['office']==office:
        if proof['deck_sha256']!=source_hash:raise ValueError('reference source changed during render')
        memo.update(key=key,folder=folder,pdf=proof['sha256'],
                    png=[(p['png'],p['sha256']) for p in proof['pages']])
        record('reference.rendered',source=source_hash,pdf=proof['sha256'])
    return proof


def keys(text):
    return Counter(k for k,_ in numbers(text))


def measures(text):
    # Only explicit, dimension-preserving metric conversions. Skip dates and source locators.
    for key,raw,unit in observations(text):
        if not unit:continue
        q=quantity(key,unit)
        if q is not None:yield q,key,raw,unit


def address(loc):
    path=[int(v) for v in re.findall(r'(?:shape|member)\[(\d+)\]',loc)]
    cell=re.search(r'\.cell\[(\d+),(\d+)\]$',loc)
    point=re.search(r'\.series\[(\d+)\]\.point\[(\d+)\]$',loc)
    return dict(object=loc,object_path=path,
                cell=list(map(int,cell.groups())) if cell else None,
                series_point=list(map(int,point.groups())) if point else None)


def fields(pg):
    result=dict(display_text(pg))
    def walk(items,prefix):
        for item in items:
            loc=prefix+'['+str(item['id'])+']'
            if item.get('group'):walk(item['group'],loc+'.member')
            spec=item.get('chart_content')
            if not spec:continue
            for i,s in enumerate(spec['series'],1):
                result[loc+'.legend['+str(i)+']']=s.get('name') or ''
            for axis in ('x_title','y_title'):
                result[loc+'.'+axis]=spec.get(axis) or ''
            for i,cat in enumerate(spec.get('categories',[]),1):
                result.setdefault(loc+'.category['+str(i)+']',str(cat))
    walk(pg['shapes'],'shape')
    return result


def citation(ref):
    return (ref.get('sha256'),ref.get('loc'),ref.get('quote'))


def grounded(pg,label,key):
    # Require an unambiguous direct association, not two unrelated tokens in a paragraph.
    if not label or not str(label).strip():return []
    anchor=r'(?<![\w.])'+re.escape(normalized(str(label)).strip())+r'(?![A-Za-z0-9_])'
    result=[]
    for ref in pg['sources']:
        if ref.get('quote_check')!='matched' or not ref.get('sha256'):continue
        quote=normalized(ref['quote'])
        for match in re.finditer(anchor,quote):
            tail=quote[match.end():].lstrip(' \t:=：为')
            pair=next(numbers(tail),None)
            if pair and pair[0]==key and tail.startswith(pair[1]):
                result.append(ref)
                break
    return result


def classify(original,pages,touched,plan=None):
    old=Presentation(original)
    missing=defaultdict(list)
    inventory=[]
    removed_units=defaultdict(list)
    order=(plan or {}).get('page_order',list(range(1,len(pages)+1)))
    for i,pg in enumerate(pages,1):
        before=dict(slideinfo(old.slides[i-1]),claim='',sources=pg['sources'])
        prev,current=fields(before),fields(pg)
        labels=locations(pg)
        inventory.append((prev,current,labels))
        if i not in touched:continue
        for loc,text in prev.items():
            if loc=='claim':continue
            now=current.get(loc,'')
            if now==text:continue
            origin=dict(page=order.index(i)+1,original_page=i,**address(loc))
            for key in keys(text)-keys(now):
                missing[key].append(origin)
            still=Counter(q for q,*_ in measures(now))
            for q,key,raw,unit in measures(text):
                if still[q]:
                    still[q]-=1
                else:removed_units[q].append((key,dict(origin,literal=raw,unit=unit)))
    count=0
    for i,pg in enumerate(pages,1):
        prev,current,labels=inventory[i-1]
        bykey={next(numbers(n['literal']))[0]:n for n in pg['number_review']}
        hits=[]
        positions=defaultdict(list)
        aliases=defaultdict(list)
        for where,text in current.items():
            for key in keys(text):positions[key].append(where)
            for q,key,raw,unit in measures(text):
                if q not in removed_units:continue
                prior=[v for token,v in removed_units[q] if token!=key]
                if prior:aliases[key,raw,unit].append((where,prior))
        for (key,raw,unit),matches in aliases.items():
            origins=[]
            for _,prior in matches:
                for entry in prior:
                    if entry not in origins:origins.append(entry)
            hits.append(dict(literal=raw,unit=unit,remaining=list(dict.fromkeys(w for w,_ in matches)),
                             removed_from=origins,reason='same physical quantity in another unit; verify scope',
                             original_page=i,page=order.index(i)+1))
            if key in bykey:
                bykey[key]['also_removed_by_edit']=True
                if bykey[key]['state']=='quote_token':bykey[key]['state']='check_context'
        for key,origins in missing.items():
            seen=positions.get(key,[])
            if not seen:continue
            n=bykey.get(key)
            literal=n['literal'] if n else str(key[1])
            details=dict(literal=literal,remaining=seen,removed_from=origins,
                         original_page=i,page=order.index(i)+1)
            keep=[]
            reason='related text, speaker notes, legend or unresolved evidence'
            if plan and n and n['state']=='quote_token' and not set(seen)-set(labels)-{'claim'}:
                for where in seen:
                    if where=='claim':continue
                    point=address(where)
                    label=labels[where][0]
                    refs=grounded(pg,label,key)
                    if len(refs)!=1 or prev.get(where)!=current[where]:break
                    ref=refs[0]
                    if 'claim' in seen and (normalized(pg['claim']).strip()!=normalized(ref['quote']).strip()
                                               or keys(pg['claim'])[key]!=1):break
                    independent=True
                    for origin in origins:
                        j=origin['original_page']
                        other=pages[j-1]
                        a,b,pos=inventory[j-1]
                        src=origin['object']
                        op_id=origin['object_path'][-1] if origin['object_path'] else None
                        ops=plan['pages'][j-1].get('ops',[])
                        ops=[op for op in ops if op.get('id')==op_id and op.get('why') and
                             (op['op'] in ('chart','point') and origin['series_point'] or
                              op['op']=='cell' and op.get('cell')==origin['cell'])]
                        new=list(keys(b.get(src,''))-keys(a[src]))
                        other_group=pos.get(src,('',))[0]
                        links=grounded(other,other_group,new[0]) if len(new)==1 else []
                        same=i==j
                        if not same and normalized(other_group)==normalized(label):
                            # Same series and point on another slide need distinct original panel identities.
                            titles=[next((o.get('text') for o in old_pg['shapes']
                                         if o.get('text') and 'TITLE' in str(o.get('kind'))),'')
                                    for old_pg in (slideinfo(old.slides[j-1]),slideinfo(old.slides[i-1]))]
                            if not all(titles) or normalized(titles[0])==normalized(titles[1]):
                                independent=False
                                break
                        # A distinct cited line is mandatory even when page titles differ.
                        if (len(ops)!=1 or len(links)!=1 or citation(links[0])[:2]==citation(ref)[:2]
                            or keys(links[0]['quote'])[key] or links[0]['quote']==ref['quote']
                            or same and (not other_group or normalized(label)==normalized(other_group)
                                         or not point['cell'] or not origin['cell'])
                            or not same and (i in touched or plan['pages'][i-1].get('ops')
                                              or plan['pages'][i-1].get('notes'))):
                            independent=False
                            break
                    if not independent:break
                    keep.append(dict(**point,group=label,source=citation(ref),original_value=prev[where]))
                else:
                    if len(keep)==1:
                        pg.setdefault('retained_values',[]).append(dict(**details,observations=keep,
                             basis='distinct cited observation; unchanged native value; pixel and workbook verification required'))
                        continue
            hits.append(dict(**details,reason=reason))
            if n:
                n['also_removed_by_edit']=True
                if n['state']=='quote_token':n['state']='check_context'
        if hits:
            pg['possible_old_values']=hits
            pg.setdefault('issues',[]).append('Review possible old values in notes, captions or other pages. See possible_old_values.')
            count+=len(hits)
    return count


def leaf(sl,path):
    for ident in path:
        matches=[s for s in sl.shapes if s.shape_id==ident]
        if len(matches)!=1:raise ValueError('ambiguous object path')
        sl=matches[0]
    return sl


def book(shape):
    if not shape.has_chart:return None
    from opc_audit import check_chart
    ch=shape.chart_part
    check_chart(ch)
    books=[r.target_part for r in ch.rels.values() if not r.is_external and r.reltype.endswith('/package')]
    if len(books)!=1:raise ValueError('cannot prove original workbook')
    return digest_bytes(books[0].blob)


def digest_bytes(b):return hashlib.sha256(b).hexdigest()


def certify_retained(plan,pages,doc,version,work,audit):
    from PIL import Image
    from lxml import etree
    retained=[v for pg in pages for v in pg.get('retained_values',[])]
    if not retained:return []
    src=Path(plan['start'])
    if digest(src)!=plan['sha256']:raise ValueError('original revision changed')
    folder=work/'reference-render'
    folder.mkdir()
    ref=folder/'talk.pptx'
    shutil.copyfile(src,ref)
    old=Presentation(ref)
    proof=original_render(ref,folder,old,plan['sha256'],audit['preview']['office'])
    if proof['state']!='exported' or proof['office']!=audit['preview']['office']:
        raise ValueError('reference render unavailable or incomparable')
    results=[]
    for v in retained:
        i,j=v['original_page'],v['page']
        rec=v['observations'][0]
        a=leaf(old.slides[i-1],rec['object_path'])
        b=leaf(doc.slides[j-1],rec['object_path'])
        wb=book(a)
        if wb!=book(b):raise ValueError('protected workbook changed')
        with Image.open(folder/proof['pages'][i-1]['png']) as x,Image.open(version/audit['preview']['pages'][j-1]['png']) as y:
            if x.size!=y.size:raise ValueError('canvas changed')
            box=(0,0,*x.size)
            if j in audit['touched_pages']:
                if len(rec['object_path'])!=1 or not rec['cell'] or a.rotation or b.rotation:
                    raise ValueError('nested, rotated or linked observation requires inspection')
                r,c=rec['cell']
                def frame(shape):
                    t=shape.table
                    if t.cell(r,c).is_spanned or t.cell(r,c).is_merge_origin:
                        raise ValueError('merged observation needs inspection')
                    u=shape.left+sum(t.columns[k].width for k in range(c))
                    w=shape.top+sum(t.rows[k].height for k in range(r))
                    return (u,w,u+t.columns[c].width,w+t.rows[r].height)
                if frame(a)!=frame(b):raise ValueError('protected cell moved')
                box=tuple(round(k*f) for k,f in zip(frame(a),(x.width/old.slide_width,x.height/old.slide_height)*2))
                if box[2]<=box[0] or box[3]<=box[1]:raise ValueError('empty cell region')
                native=lambda obj:etree.tostring(obj.table.cell(r,c)._tc,method='c14n')
                if native(a)!=native(b):raise ValueError('protected cell changed')
            elif j not in audit['fidelity']['untouched_pages_byte_identical']:
                raise ValueError('reference page differs')
            left=x.crop(box).convert('RGB').tobytes()
            if left!=y.crop(box).convert('RGB').tobytes():raise ValueError('reference pixels changed')
            results.append(dict(**v,region=list(box),pixel_sha256=digest_bytes(left),workbook_sha256=wb))
    return results
