"""Apply guarded local edits to an existing presentation. See references/edit.md."""
from deck import *
from difflib import unified_diff

def view(obj):
    if obj.has_chart:
        return describe_chart(obj.chart)
    if hasattr(obj,'image'):
        return dict(sha256=hashlib.sha256(obj.image.blob).hexdigest(),crop=[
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
    for para in tf.paragraphs:
        for run in para.runs:
            if old in run.text and '\n' not in op['after']:
                run.text=run.text.replace(old,op['after'],1)
                return
    if not op.get('reformat') or old!=tf.text:
        raise ValueError('Mixed runs. Edit one run or explicitly replace whole field with reformat=true.')
    fill(tf,op['after'],op.get('pt'))

def patch_slide(sl,op):
    target=next((s for s in sl.shapes if s.shape_id==op['id']),None)
    if target is None or not op.get('why'):
        raise ValueError('Check target id and give edit reason')
    before=view(target)
    kind=op['op']
    if kind=='text':
        replace_text(target.text_frame,op)
    elif kind=='cell':
        cell=target.table.cell(*op['cell'])
        if cell.is_spanned:
            raise ValueError('Edit the merge origin')
        replace_text(cell.text_frame,op)
    elif kind=='chart':
        if op['before']!=before or len(target.chart.plots)!=1 or 'categories' not in before:
            raise ValueError('Chart mismatch or unsupported combination chart')
        c=op['after']
        if set(c)-{'categories','series','formats'}:
            raise ValueError('Data replacement only. Use categories, series and optional formats.')
        data=data_for(c,before['series'])
        target.chart.replace_data(data)
        compare_native(c,view(target))
    elif kind=='picture':
        if before['sha256']!=op['before']:
            raise ValueError('Image hash mismatch')
        from PIL import Image
        x,y,w,h=target.left,target.top,target.width,target.height
        filename=op['after']
        with Image.open(filename) as im:
            iw,ih=im.size
        scale=min(w/iw,h/ih)
        _,rid=sl.part.get_or_add_image_part(filename)
        blip=target._element.find('.//'+qn('a:blip'))
        blip.set(qn('r:embed'),rid)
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
    changed_slides=sorted(by_slide[k] for k in changed if k in by_slide)
    changed_notes=sorted(by_notes[k] for k in changed if k in by_notes)
    unknown=[k for k in changed if k.startswith('ppt/slides/') and k not in by_slide]
    protected_changed=[k for k in changed if re.match(r'ppt/(slideMasters|slideLayouts|theme)/',k)]
    media=[k for k in changed if k.startswith('ppt/media/')]
    return dict(changed_parts=changed,changed_slides=changed_slides,changed_notes_slides=changed_notes,
                unknown_slide_parts=unknown,protected_changed=protected_changed,media_changed=media,
                untouched_pages_byte_identical=sorted(p for p,n in page_slide.items() if n not in changed),
                only_touched_changed=set(changed_slides)<=set(touched) and set(changed_notes)<=set(touched)
                and not unknown)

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
    if f.exists() or f.resolve()==src.resolve():
        raise ValueError('Use a new output directory')
    index=[]
    expected=set()
    rejected=[]
    for i,(sl,pg) in enumerate(zip(p.slides,entries),1):
        if pg['page']!=i:
            raise ValueError('Wrong slide order')
        issues=[]
        refs=sources(pg,issues)
        log=[]
        for k,op in enumerate(pg.get('ops',[])):
            try:
                log.append(patch_slide(sl,op))
                expected.add(i)
            except ValueError as exc:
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
                  rejected=rejected,fidelity=fid,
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
