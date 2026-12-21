"""Apply guarded local edits to an existing presentation. See references/edit.md."""
from deck import *
from difflib import unified_diff
from io import BytesIO

def view(obj):
    if obj.has_chart:
        return describe_chart(obj.chart)
    if hasattr(obj,'image'):
        nv=obj._element.find('.//'+qn('p:cNvPr'))
        return dict(sha256=hashlib.sha256(obj.image.blob).hexdigest(),name=obj.name,
                    alt=nv.get('descr','') if nv is not None else '',crop=[
                    obj.crop_left,obj.crop_top,obj.crop_right,obj.crop_bottom])
    return text_of(obj)

def describe(sl):
    data=slideinfo(sl)
    for shape,d in zip(sl.shapes,data['shapes']):
        d['value']=view(shape)
    return data

def compare(before,after):
    a=Presentation(before)
    b=Presentation(after)
    out=[]
    for i in range(max(len(a.slides),len(b.slides))):
        def dump(p):
            if i>=len(p.slides):
                return []
            return json.dumps(describe(p.slides[i]),ensure_ascii=False,indent=2).splitlines()
        diff=list(unified_diff(dump(a),dump(b),fromfile='before',tofile='after',lineterm=''))
        out.append(dict(page=i+1,changed=bool(diff),delta=diff))
    return out

def replace_text(tf,op):
    old=op['before']
    if not old or tf.text.count(old)!=1:
        raise ValueError('Expected exactly one text match')
    start=tf.text.index(old)
    end=start+len(old)
    # Check against the complete field, including numbers split across runs.
    numeric=r'[+\-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?'
    for hit in re.finditer(numeric,tf.text):
        if hit.start()<start<hit.end() or hit.start()<end<hit.end():
            raise ValueError('Partial numeric match. Supply the complete number or full field.')
    for para in tf.paragraphs:
        for run in para.runs:
            if old in run.text and '\n' not in op['after']:
                run.text=run.text.replace(old,op['after'],1)
                return
    if not op.get('reformat') or old!=tf.text:
        raise ValueError('Mixed runs. Edit one run or explicitly replace whole field with reformat=true.')
    fill(tf,op['after'],op.get('pt'))

def picture_area(sl,target,iw,ih,use_frame):
    """Recover an untouched contain-fit slot only if it is centered and unobstructed."""
    area=(target.left,target.top,target.width,target.height)
    if use_frame or not target.is_placeholder: return area
    slot=sl.slide_layout.placeholders.get(target.placeholder_format.idx)
    if slot is None: return area
    rect=(slot.left,slot.top,slot.width,slot.height)
    if None in rect: return area
    x,y,w,h=area
    a,b,c,d=rect
    if max(abs(2*(x-a)+w-c),abs(2*(y-b)+h-d))>12700: return area
    if min(abs(w-c),abs(h-d))>6350 or w>c+6350 or h>d+6350: return area
    ratio=min(c/iw,d/ih)
    left,top=a+(c-iw*ratio)/2,b+(d-ih*ratio)/2
    for shape in sl.shapes:
        if shape.shape_id==target.shape_id: continue
        u,v,sw,sh=shape.left,shape.top,shape.width,shape.height
        if None in (u,v,sw,sh): return area
        if min(left+iw*ratio,u+sw)-max(left,u)>0 and min(top+ih*ratio,v+sh)-max(top,v)>0:
            return area
    return rect


def patch_slide(sl,op):
    if not isinstance(op,dict) or type(op.get('id')) is not int or not {'op','before','after'}<=set(op):
        raise ValueError('Supply object id, operation, before and after')
    target=next((s for s in sl.shapes if s.shape_id==op['id']),None)
    if target is None or not op.get('why'):
        raise ValueError('Check target id and give edit reason')
    before=view(target)
    kind=op['op']
    if kind in ('text','cell') and not all(isinstance(op[k],str) for k in ('before','after')):
        raise ValueError('Text and cell edits require text strings')
    if kind=='text':
        if not target.has_text_frame: raise ValueError('Expected text shape')
        replace_text(target.text_frame,op)
    elif kind=='cell':
        rc=op.get('cell')
        if (not target.has_table or not isinstance(rc,(list,tuple)) or len(rc)!=2
                or any(type(x) is not int or x<0 or x>=n for x,n in zip(rc,(len(target.table.rows),len(target.table.columns))))):
            raise ValueError('Cell index outside table')
        cell=target.table.cell(*op['cell'])
        if cell.is_spanned:
            raise ValueError('Edit the merge origin')
        replace_text(cell.text_frame,op)
    elif kind=='chart':
        if (not target.has_chart or op['before']!=before or len(target.chart.plots)!=1 or 'categories' not in before
                or (before.get('data_labels') or {}).get('manual')):
            raise ValueError('Chart mismatch or unsupported combination chart')
        c=op['after']
        if not isinstance(c,dict) or not {'categories','series'}<=set(c) or set(c)-{'categories','series','formats'}:
            raise ValueError('Data replacement only. Use categories, series and optional formats.')
        if 'line_display' in before:
            old=[s['name'] for s in before['series']]
            new=list(c['series'])
            if (len(new)!=len(old) or len(set(old))!=len(old) or
                    any(k in old and old[i]!=k for i,k in enumerate(new))):
                raise ValueError('Line styles follow the series order. Map moved series before editing.')
        if (target.chart._chartSpace.find('.//'+qn('c:dPt')) is not None and
                list(map(str,c['categories']))!=list(map(str,before['categories']))):
            raise ValueError('Review point overrides before changing categories')
        data=data_for(c,before['series'])
        target.chart.replace_data(data)
        preserved={k:before[k] for k in ('data_labels','kind','blanks','line_display','plot_markers',
                   'legend','legend_position','legend_position_mode','legend_inside','tick_format','tick_format_linked') if k in before}
        compare_native(dict(c,**preserved),view(target))
    elif kind=='picture':
        if not isinstance(before,dict) or before.get('sha256')!=op['before'] or 'crop' not in before:
            raise ValueError('Image hash mismatch')
        from PIL import Image
        x,y,w,h=target.left,target.top,target.width,target.height
        filename=op['after']
        blips=target._element.findall('.//'+qn('a:blip'))
        if (len(blips)!=1 or not blips[0].get(qn('r:embed')) or blips[0].get(qn('r:link'))
                or any(n.tag.endswith('}svgBlip') for n in blips[0].iter())):
            raise ValueError('Linked, alternate or vector picture requires an explicit mapping')
        if any(abs(v)>1e-5 for v in before['crop']) and op.get('fit')!='contain':
            raise ValueError('Cropped image. Verify full replacement and request fit=contain')
        blip=blips[0]
        old=blip.get(qn('r:embed'))
        if not isinstance(filename,str) or not Path(filename).is_file():
            raise ValueError('Missing replacement image')
        with Image.open(filename) as im:
            iw,ih=im.size
            im.verify()
        x,y,w,h=picture_area(sl,target,iw,ih,op.get('area')=='frame')
        scale=min(w/iw,h/ih)
        _,rid=sl.part.get_or_add_image_part(filename)
        blip.set(qn('r:embed'),rid)
        nv=target._element.find('.//'+qn('p:cNvPr'))
        title=op.get('caption') or Path(filename).name
        nv.set('name',title)
        nv.set('descr',op.get('alt') or title)
        nv.attrib.pop('title',None)
        ns='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
        if old!=rid and not any(k.startswith(ns) and v==old for n in sl._element.iter() for k,v in n.attrib.items()):
            sl.part.drop_rel(old)
        for key in ('crop_left','crop_right','crop_top','crop_bottom'):
            setattr(target,key,0.0)
        target.width,target.height=round(iw*scale),round(ih*scale)
        target.left,target.top=x+(w-target.width)//2,y+(h-target.height)//2
    else:
        raise ValueError('Unknown operation')
    return dict(id=target.shape_id,why=op['why'],op=kind,old=before,new=view(target))

def protected(src):
    with zipfile.ZipFile(src) as z:
        return {k:hashlib.sha256(ET.tostring(ET.fromstring(z.read(k)),method='c14n')).hexdigest()
                for k in z.namelist() if re.fullmatch(r'ppt/(slideMasters|slideLayouts|theme)/[^/]+\.xml',k)}

def parts(path):
    with zipfile.ZipFile(path) as z:
        return {k:hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist()}

def fidelity(before,after,touched,page_slide,page_notes):
    a,b=parts(before),parts(after)
    changed=sorted(k for k in set(a)|set(b) if a.get(k)!=b.get(k))
    by_slide={v:k for k,v in page_slide.items()}
    by_notes={v:k for k,v in page_notes.items()}
    def relationship_owners(by_name):
        return {str(Path(k).parent.as_posix())+'/_rels/'+Path(k).name+'.rels':v for k,v in by_name.items()}
    owners={**by_slide,**by_notes,**relationship_owners(by_slide),**relationship_owners(by_notes)}
    changed_slides=sorted({by_slide[k] for k in changed if k in by_slide})
    changed_notes=sorted({by_notes[k] for k in changed if k in by_notes})
    changed_relations=sorted({owners[k] for k in changed if k in owners and k.endswith('.rels')})
    changed_pages={owners[k] for k in changed if k in owners}
    unknown=[k for k in changed if k.startswith(('ppt/slides/','ppt/notesSlides/')) and k not in owners]
    protected_changed=[k for k in changed if re.match(r'ppt/(slideMasters|slideLayouts|theme)/',k)]
    media=[k for k in changed if k.startswith('ppt/media/')]
    return dict(changed_parts=changed,changed_slides=changed_slides,changed_notes_slides=changed_notes,
                unknown_slide_parts=unknown,protected_changed=protected_changed,media_changed=media,
                changed_relationship_pages=changed_relations,
                untouched_pages_byte_identical=sorted(set(page_slide)-set(touched)-changed_pages),
                only_touched_changed=changed_pages<=set(touched) and not unknown)

def revise(planfile,output,skip=False):
    start=time.monotonic()
    plan=read(planfile)
    src=Path(plan['start'])
    if digest(src)!=plan['sha256']:
        raise ValueError('Wrong source revision')
    p=Presentation(src)
    entries=plan['pages']
    if len(entries)!=len(p.slides):
        raise ValueError('Provide one entry per original page in order')
    out=Path(output)
    out.mkdir(parents=True,exist_ok=True)
    f=out/'talk.pptx'
    if any(out.iterdir()) or f.resolve()==src.resolve():
        raise ValueError('Use a new output directory')
    index=[]
    expected=set()
    rejected=[]
    for i,pg in enumerate(entries,1):
        sl=p.slides[i-1]
        if pg['page']!=i:
            raise ValueError('Wrong slide order')
        issues=[]
        refs=sources(pg,issues)
        log=[]
        for k,op in enumerate(pg.get('ops',[])):
            snapshot=BytesIO()
            p.save(snapshot)
            try:
                log.append(patch_slide(sl,op))
                expected.add(i)
            except (ValueError,KeyError,IndexError,TypeError,OSError) as exc:
                snapshot.seek(0)
                p=Presentation(snapshot)
                sl=p.slides[i-1]
                rejected.append(dict(page=i,op=k,reason=str(exc)))
                issues.append('Rejected edit: '+str(exc))
        if pg.get('notes'):
            guard=pg.get('notes_before')
            current=notes(sl)
            if guard is not None and guard not in current:
                rejected.append(dict(page=i,op='notes',reason='Old notes text not found'))
                issues.append('Rejected notes: old text not found')
            else:
                try:
                    annotate(sl,pg,refs)
                    expected.add(i)
                except ValueError as exc:
                    rejected.append(dict(page=i,op='notes',reason=str(exc)))
                    issues.append('Rejected notes: '+str(exc))
        if not notes(sl):
            issues.append('No speaker notes')
        index.append(dict(page=i,role=pg['role'],claim=pg['claim'],seconds=pg['seconds'],
                          issues=issues,sources=refs,edits=log,uncertainty=pg.get('uncertainty',[])))
    p.save(f)
    changes=compare(src,f)
    write(out/'diff.json',changes)
    restored=Presentation(f)
    page_slide={};page_notes={}
    for item,sl in zip(index,restored.slides):
        item.update(describe(sl),geometry=geometry(sl,restored))
        page_slide[item['page']]=str(sl.part.partname).lstrip('/')
        page_notes[item['page']]=str(sl.notes_slide.part.partname).lstrip('/') if sl.has_notes_slide else None
        last={op['id']:op for op in item['edits']}
        for shape in sl.shapes:
            op=last.get(shape.shape_id)
            if op and op['new']!=view(shape):
                raise ValueError('Object changed during save: '+str(shape.shape_id))
    number_summary=attach_numbers(index)
    write(out/'pages.json',index)
    write(out/'plan.json',plan)
    unexpected=[c['page'] for c in changes if c['changed'] and c['page'] not in expected]
    flags=[]
    if rejected:
        flags.append('Rejected edits: '+', '.join(str(r['page']) for r in rejected))
    if unexpected:
        flags.append('Unexpected page changes')
    if any(not c['changed'] and c['page'] in expected for c in changes):
        flags.append('Intended edit did not change the audited page')
    fid=fidelity(src,f,expected,page_slide,{k:v for k,v in page_notes.items() if v})
    if protected(src)!=protected(f) or fid['protected_changed']:
        flags.append('Master/layout/theme changed')
    if not fid['only_touched_changed']:
        flags.append('Untouched slide part changed')
    if plan.get('count',len(index))!=len(index):
        flags.append('Count constraint')
    if sum(pg['seconds'] for pg in entries)>plan['budget_s']:
        flags.append('Time constraint')
    try:
        proof=dict(state='skipped') if skip else render(f,out,restored)
    except Exception as exc:
        proof=dict(state='failed',reason=str(exc))
    manifest=dict(case_id=plan['case_id'],status='partial',start_sha256=digest(src),sha256=digest(f),
                  artifact='talk.pptx',page_map='pages.json',diff='diff.json',changes=plan['changes'],
                  evidence_sha256={k:digest(out/k) for k in ('plan.json','pages.json','diff.json')},
                  touched_pages=sorted(expected),unexpected_pages=unexpected,flags=flags,preview=proof,
                  rejected=rejected,fidelity=fid,number_review=number_summary,
                  pptx=pptx.__version__,elapsed_s=round(time.monotonic()-start,2))
    write(out/'audit.json',manifest)
    print('Touched',sorted(expected),'rejected',len(rejected),'unexpected',unexpected,'flags',flags,'render',proof['state'])
    return manifest

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('mode',choices=['edit','diff','scan'])
    ap.add_argument('src')
    ap.add_argument('dest')
    ap.add_argument('report',nargs='?')
    args=ap.parse_args()
    if args.mode=='edit':
        revise(args.src,args.dest)
    elif args.mode=='scan':
        write(args.dest,dict(sha256=digest(args.src),pages=[describe(sl) for sl in Presentation(args.src).slides]))
    else:
        if not args.report:
            ap.error('diff BEFORE.pptx AFTER.pptx REPORT.json')
        write(args.report,compare(args.src,args.dest))
