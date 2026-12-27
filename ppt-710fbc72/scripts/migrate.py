"""Translate a provenance plan from an existing deck onto target master/layout slots."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
from deck import *
from retain import chart_policy
import notation
import assignment
from collections import defaultdict
from io import BytesIO
import math

def key(page,obj):
    return f'{page}.{obj.shape_id}'

def paths(shapes,prefix):
    for shape in shapes:
        ref=prefix+'.'+str(shape.shape_id)
        yield ref,shape
        if hasattr(shape,'shapes'):
            yield from paths(shape.shapes,ref)


def lookup(p):
    objects={}
    for i,sl in enumerate(p.slides,1):
        for ref,s in paths(sl.shapes,str(i)):
            if ref in objects:raise ValueError('Ambiguous source path '+ref)
            objects[ref]=s
    return objects

def label(s):
    if hasattr(s,'shapes'):return 'group'
    if s.has_chart:
        return 'chart'
    if s.has_table:
        return 'table'
    if hasattr(s,'image'):
        return 'image'
    if s.has_text_frame and s.text.strip():
        return 'text'
    return 'other'

def layout_map(values,count,available):
    if values is None:return {}
    if not isinstance(values,list):raise ValueError('Expected an ordered layouts array')
    selected={}
    for i,row in enumerate(values,1):
        page=row.get('page',i) if isinstance(row,dict) else i
        k=row.get('layout_index') if isinstance(row,dict) else row
        if type(page)!=int or not 1<=page<=count or page in selected or type(k)!=int or not 0<=k<available:
            raise ValueError('Invalid or duplicate page/layout index. Check the target template.')
        selected[page]=k
    return selected


def requested(case):
    if not case:return None
    from order_check import layout_pins
    return [dict(page=page,layout_index=k) for page,k in layout_pins(case).items()]


def suggest(start,template,out,case=None,request=None):
    from reading_direction import direction,requested_direction,page_direction
    before,target=Presentation(start),Presentation(template)
    default_direction=requested_direction(case,request)
    choices=[]
    for i,l in enumerate(layouts(target)):
        writable=[s for s in l.placeholders if s.placeholder_format.type not in
                  (PH.DATE,PH.FOOTER,PH.SLIDE_NUMBER,PH.TITLE,PH.CENTER_TITLE)]
        boxes=[s for s in writable if None not in box(s)]
        first=next((s for s in l.placeholders if s.placeholder_format.type in (PH.TITLE,PH.CENTER_TITLE)),None)
        has_title=first is not None
        choices.append(dict(layout=i,name=l.name,master=str(l.slide_master.part.partname),title_slot=has_title,title_box=box(first) if has_title else None,
                            title_direction=direction(first) if has_title else None,
                            directions={s.placeholder_format.idx:direction(s) for s in boxes},
                            roles={s.placeholder_format.idx:str(s.placeholder_format.type).split(' ')[0] for s in boxes},
                            slots={s.placeholder_format.idx:box(s) for s in boxes}))
    forced=layout_map(requested(case),len(before.slides),len(choices))
    limits={}
    if request:
        explicit=layout_map(request.get('layouts'),len(before.slides),len(choices))
        if len(request['pages'])!=len(before.slides):raise ValueError('Select slots manually for page splits')
        for i,pg in enumerate(request['pages'],1):
            if pg['old_pages']!=[i]:raise ValueError('Select slots manually for altered page order')
            pins=[m[i] for m in (forced,explicit) if i in m]
            if 'layout' in pg:pins.append(pg['layout'])
            if pins:
                if len(set(pins))!=1 or type(pins[0])!=int or not 0<=pins[0]<len(choices):
                    raise ValueError('Inconsistent layout requirements')
                forced[i]=pins[0]
            for block in pg['blocks']:
                ref=block.get('from')
                if not ref or ref in limits or 'box' in block or 'abs_pt' in block:
                    raise ValueError('Automatic mapping needs one source per whole slot')
                limits[ref]=block
    rows=[]
    for i,sl in enumerate(before.slides,1):
        title=sl.shapes.title
        def mark(obj,item,ref):
            item.update(ref=ref,type=label(obj))
            for child,sub in zip(getattr(obj,'shapes',()),item.get('group',[])):
                mark(child,sub,ref+'.'+str(child.shape_id))
            return item
        items=[mark(s,inventory(s),key(i,s)) for s in sl.shapes]
        content=[assignment.item(ref,s,label(s),text_of(s)) for ref,s in paths(sl.shapes,str(i))
                 if (title is None or key(i,title)!=ref) and label(s) not in ('group','other')]
        wanted=page_direction(default_direction,request['pages'][i-1] if request else {})
        title_axis=wanted or (direction(title) if title is not None and i not in forced else None)
        leaves=dict(paths(sl.shapes,str(i)))
        for spec in content:
            if spec['role']=='text':
                obj=leaves[spec['ref']]
                spec['direction']=wanted or (direction(obj) if i not in forced else None)
        if request:
            for spec in content:
                block=limits.get(spec['ref'],{})
                if spec['role']=='chart' and block.get('retain_native') is True:
                    spec['inset_native']=True
                if 'slot' in block:spec['fixed']=block['slot']
                if 'pt' in block:spec['min_pt']=block['pt']
        native_only=[ref for ref,s in paths(sl.shapes,str(i)) if label(s)=='other']
        def ranked(l):
            option=assignment.rank(dict(l,expected_title_direction=title_axis),content,target.slide_width.pt,target.slide_height.pt,title is not None)
            option['native_review']=native_only
            return option
        options=[ranked(choices[forced[i]])] if i in forced else sorted(map(ranked,choices),key=assignment.order)[:3]
        rows.append(dict(old_page=i,title_from=key(i,title) if title is not None else None,
                         objects=items,notes=notes(sl),contract_layout=forced.get(i),candidates=options))
    write(out,dict(start_sha256=digest(start),target_sha256=digest(template),source=rows))
    print(len(rows),'source slides,',len(choices),'layout options')

def native_chart(obj):
    c=obj.chart
    kinds={str(getattr(__import__('pptx.enum.chart',fromlist=['XL_CHART_TYPE']).XL_CHART_TYPE,k)):k
           for k in ('COLUMN_CLUSTERED','BAR_CLUSTERED','LINE','LINE_MARKERS')}
    kind=kinds.get(str(c.chart_type))
    if not kind or len(c.plots)!=1 or not c.value_axis.has_title:
        raise ValueError('Complex chart or missing axis unit. Supply verified replacement and explain.')
    cats=c.plots[0].categories
    if cats.depth!=1 or len({s.name for s in c.series})!=len(c.series):
        raise ValueError('Complex categories or duplicate series')
    if any(n.tag in {qn('c:trendline'),qn('c:errBars'),qn('c:dispUnits'),qn('c:logBase'),qn('c:dateAx')}
           for n in c._chartSpace.iter()):
        raise ValueError('Statistical, logarithmic, date or display-unit charts need verified mapping')
    meta=describe_chart(c)
    if isinstance(meta.get('point_colors'),dict):
        raise ValueError(meta['point_colors']['manual'])
    if (meta.get('data_labels') or {}).get('manual'):
        raise ValueError('Per-point or custom series labels require verified manual mapping')
    meta['kind']=kind
    rows=meta['series']
    meta['formats']={r['name']:r['number_format'] for r in rows}
    meta['series']={r['name']:r['values'] for r in rows}
    return meta

def recover(obj,b,assets,ref):
    mode=label(obj)
    if mode=='text':
        b['text']=obj.text
        runs=notation.capture(obj.text_frame)
        if runs:b['notation']=runs
    elif mode=='table':
        b['table']=[[c.text for c in row.cells] for row in obj.table.rows]
        rich=[]
        for i,row in enumerate(obj.table.rows):
            for j,c in enumerate(row.cells):
                if c.is_spanned: continue
                runs=notation.capture(c.text_frame)
                if runs:rich.append(dict(cell=[i,j],notation=runs))
        if rich:b['cell_notation']=rich
        b.update(grid_info(obj.table))
        b.setdefault('first_row',obj.table.first_row)
        alignment=notation.table_alignment(obj.table)
        if alignment:b['source_alignment']=alignment
        validate_grid(b['table'],b['merges'])
    elif mode=='image':
        img=obj.image
        if img.ext.lower() not in ('png','jpeg','jpg','bmp','gif','tiff','tif'):
            raise ValueError('Unsupported picture type')
        crops=(obj.crop_left,obj.crop_top,obj.crop_right,obj.crop_bottom)
        if any(crops):
            # Never expose previously hidden pixels. Inner pixel bounds are
            # deliberately rounded inward, including fractional crop edges.
            from PIL import Image
            if any(v<0 or v>=1 for v in crops):
                raise ValueError('A padded or invalid crop needs verified mapping')
            name=assets/(ref+'.png')
            with Image.open(BytesIO(img.blob)) as im:
                if getattr(im,'n_frames',1)!=1 or im.getexif().get(274,1)!=1:
                    raise ValueError('Check orientation and frames before cropping')
                w,h=im.size
                l,t,r,d=crops
                rect=[math.ceil(w*l-1e-8),math.ceil(h*t-1e-8),math.floor(w*(1-r)+1e-8),math.floor(h*(1-d)+1e-8)]
                if rect[2]<=rect[0] or rect[3]<=rect[1]:raise ValueError('Empty crop')
                visible=im.crop(rect).convert('RGBA')
                visible.info.clear()
                visible.save(name)
                b['visible_crop']=dict(source_sha256=hashlib.sha256(img.blob).hexdigest(),
                                       original_px=[w,h],rect_px=rect,visible_sha256=digest(name))
        else:
            name=assets/(ref+'.'+img.ext)
            name.write_bytes(img.blob)
        b['image']=str(name.resolve())
    elif mode=='chart':
        b['chart']=native_chart(obj)
    else:
        raise ValueError('Use the individual member paths in scan or explain a verified replacement for '+ref)

def styles(path):
    groups={}
    with zipfile.ZipFile(path) as z:
        for k in z.namelist():
            if re.fullmatch(r'ppt/(slideMasters|slideLayouts|theme)/[^/]+\.xml',k):
                root=ET.fromstring(z.read(k))
                groups[k]=hashlib.sha256(ET.tostring(root,method='c14n')).hexdigest()
    return groups

def theme(path):
    items={}
    with zipfile.ZipFile(path) as z:
        for k in z.namelist():
            if re.fullmatch(r'ppt/theme/[^/]+\.xml',k):
                root=ET.fromstring(z.read(k))
                items[k]=dict(fonts={n.tag.split('}')[-1]:{v.get('script') or v.tag.split('}')[-1]:v.get('typeface')
                         for v in n if v.get('typeface')} for n in root.iter() if
                         n.tag in (qn('a:majorFont'),qn('a:minorFont'))},
                         colors={v.tag.split('}')[-1]:v[0].get('val') for n in root.iter(qn('a:clrScheme')) for v in n if len(v)})
    return items

def overlap_pt(a,b):
    if None in a or None in b:
        return 0.0
    ax,ay,aw,ah=a; bx,by,bw,bh=b
    return max(0.0,min(ax+aw,bx+bw)-max(ax,bx))*max(0.0,min(ay+ah,by+bh)-max(ay,by))

def textfit(s,size):
    w,h=s.width.pt,s.height.pt
    usable=max(1.0,w-14.4)
    per=usable/size
    lines=0
    for para in s.text_frame.paragraphs:
        text=''.join(r.text for r in para.runs) or para.text
        if not text.strip():
            lines+=1
            continue
        em=sum(1.0 if ord(ch)>0x2E7F else 0.55 for ch in text)
        lines+=max(1,math.ceil(em/per))
    need=lines*size*1.2+7.2
    return dict(estimated_lines=lines,estimated_height_pt=round(need,1),box_height_pt=round(h,1),
                overflow_ratio=round(need/h,3) if h>0 else None)

def review(template,f,plan):
    a=styles(template)
    b=styles(f)
    tpl=Presentation(template)
    p=Presentation(f)
    rows=[]
    for i,(sl,pg) in enumerate(zip(p.slides,plan['pages']),1):
        l=sl.slide_layout
        inherited={s.placeholder_format.idx:s for s in l.placeholders}
        shapes=[]
        for s in sl.shapes:
            item=dict(id=s.shape_id,pt=box(s),type=label(s),alerts=[])
            if s.is_placeholder:
                k=s.placeholder_format.idx
                base=inherited.get(k)
                item['slot']=k
                if base is None:
                    item['alerts'].append('slot-not-in-layout')
                else:
                    frame=box(base)
                    if pg.get('center_reason') and frame[0] is not None:
                        title=sl.shapes.title
                        source=inherited[title.placeholder_format.idx]
                        frame[0]+=round((p.slide_width-source.width)/2-source.left)/12700
                        item['placement_reason']=pg['center_reason']
                    item['slot_pt']=frame
                    if None not in frame and None not in box(s):
                        x,y,w,h=box(s)
                        a0,b0,c0,d0=frame
                        if min(x-a0,y-b0,a0+c0-x-w,b0+d0-y-h)<-1:
                            item['alerts'].append('outside-layout-slot')
                        item['delta_pt']=[round(r-v,2) for r,v in zip(box(s),frame)]
            else:
                item['alerts'].append('independent object: inspect placement')
            if label(s)=='image':
                iw,ih=s.image.size
                err=round(abs((s.width/s.height)/(iw/ih)-1),5)
                item['aspect_error']=err
                if err>.005:
                    item['alerts'].append('aspect ratio')
            item['explicit_fonts']=sorted({n.get('typeface') for n in s._element.iter() if n.get('typeface')})
            item['explicit_sizes_pt']=sorted({int(n.get('sz'))/100 for n in s._element.iter()
                                     if n.tag in (qn('a:rPr'),qn('a:defRPr')) and n.get('sz')})
            item['rgb_overrides']=sorted({n.get('val') for n in s._element.iter(qn('a:srgbClr')) if n.get('val')})
            if label(s)=='text':
                sizes=[int(n.get('sz'))/100 for n in s._element.iter()
                       if n.tag in (qn('a:rPr'),qn('a:defRPr')) and n.get('sz')]
                fit=textfit(s,sizes[0] if sizes else 18.0)
                item['fit']=fit
                if fit['overflow_ratio'] is not None and fit['overflow_ratio']>1.08:
                    item['alerts'].append('text overflow risk')
            shapes.append(item)
        collisions=[]
        for x in range(len(shapes)):
            for y in range(x+1,len(shapes)):
                area=overlap_pt(shapes[x]['pt'],shapes[y]['pt'])
                if area>0.5:
                    collisions.append(dict(a=shapes[x]['id'],b=shapes[y]['id'],area_pt2=round(area,2)))
                    shapes[x]['alerts'].append('overlaps shape '+str(shapes[y]['id']))
                    shapes[y]['alerts'].append('overlaps shape '+str(shapes[x]['id']))
        rows.append(dict(page=i,master=str(l.slide_master.part.partname),layout=str(l.part.partname),
                         layout_matches=str(l.part.partname)==str(layouts(p)[pg['layout']].part.partname),
                         collisions=collisions,shapes=shapes))
    changed=sorted(k for k in a if a[k]!=b.get(k))
    added=sorted(set(b)-set(a))
    return dict(changed_parts=changed,
                added_parts=added,
                integrity=dict(styles_unchanged=not changed,
                               page_size_template_pt=[tpl.slide_width.pt,tpl.slide_height.pt],
                               page_size_output_pt=[p.slide_width.pt,p.slide_height.pt],
                               size_matches=(tpl.slide_width,tpl.slide_height)==(p.slide_width,p.slide_height),
                               slides=len(p.slides),
                               notes_present=sum(bool(notes(sl)) for sl in p.slides)),
                template_theme=theme(template),pages=rows)

def migrate(planfile,out,skip=False,case=None):
    out=Path(out)
    assets=out/'assets'
    assets.mkdir(parents=True,exist_ok=False)
    plan=read(planfile)
    template=plan['template']
    if plan['start_sha256']!=digest(plan['start']) or plan['target_sha256']!=digest(template):
        raise ValueError('Source or template version changed. Re-scan.')
    before=Presentation(plan['start'])
    if case and read(case).get('case_id',plan['case_id'])!=plan['case_id']:raise ValueError('Case ID mismatch')
    count=len(plan['pages'])
    total=len(layouts(Presentation(template)))
    contract=layout_map(requested(case),count,total)
    permitted=read(case).get('allow_equation_layout',[]) if case else []
    planned=layout_map(plan.get('layouts'),count,total)
    for i,pg in enumerate(plan['pages'],1):
        choices=[m[i] for m in (contract,planned) if i in m]
        if 'layout' in pg:choices.append(pg['layout'])
        if not choices or len(set(choices))!=1:
            raise ValueError('Missing or conflicting layout selection at page '+str(i))
        pg['layout']=choices[0]
    src=lookup(before)
    usage=defaultdict(list)
    seen=set()
    for i,pg in enumerate(plan['pages'],1):
        old=pg['old_pages']
        if any(type(j)!=int or not 1<=j<=len(before.slides) for j in old):
            raise ValueError('Unknown old page')
        seen.update(old)
        def record(ref,purpose):
            if ref not in src or int(ref.split('.')[0]) not in old:
                raise ValueError('Undeclared source '+ref)
            usage[ref].append(dict(page=i,as_object=purpose))
            return src[ref]
        if pg.get('title_from'):
            title=record(pg['title_from'],'title')
            if pg.get('title',title.text)!=title.text and not pg.get('reason'):
                raise ValueError('Explain title change')
            pg.setdefault('title',title.text)
            if pg['title']==title.text:
                runs=notation.capture(title.text_frame)
                if runs:pg['title_notation']=runs
        pg.pop('_inherited_notes',None)
        if 'notes' not in pg:
            if len(old)==1:
                pg['notes']=notes(before.slides[old[0]-1])
                pg['_inherited_notes']=True
            else:
                pg['notes']='\n'.join(notes(before.slides[j-1]) for j in old).strip()
        for b in pg['blocks']:
            ref=b.get('from')
            if 'equation_corner' in b and (not ref or not b.get('retain_native') or
                    not isinstance(permitted,list) or ref not in permitted):
                raise ValueError('Work order does not permit repositioning this equation')
            if not ref:
                if not b.get('reason'):
                    raise ValueError('Explain new block')
                continue
            obj=record(ref,b.get('slot','free'))
            if b.get('retain_native') or label(obj)=='other':
                if len(ref.split('.'))!=2:raise ValueError('Map group transforms before retaining a native member')
                if any(k in b for k in ('image','chart','text','table')):raise ValueError('Do not replace and retain the same object')
                b['native']=dict(path=str(Path(plan['start']).resolve()),sha256=plan['start_sha256'],
                                  page=int(ref.split('.')[0]),id=obj.shape_id)
                if obj.has_chart:
                    b['native'].update(chart_policy(obj.chart_part,b,isinstance(permitted,list) and ref in permitted))
                elif 'label_position' in b or 'allow_label_move' in b or 'equation_corner' in b:
                    raise ValueError('Label movement requires a native chart')
            elif any(k in b for k in ('image','chart','text','table')):
                if not b.get('reason'):
                    raise ValueError('Explain changed content '+ref)
            else:
                recover(obj,b,assets,ref)
                if 'chart' in b and b.get('label_position'):
                    if not b.get('reason') or not b['chart'].get('data_labels'):raise ValueError('Label movement requires populated data labels and a reason')
                    b['chart']['data_labels']['position']=b['label_position']
    omitted=plan.get('omit',{})
    unknown=set(omitted)-set(src)
    if unknown or any(not isinstance(r,str) or not r.strip() for r in omitted.values()) or set(omitted)&set(usage):
        raise ValueError('Invalid omission list')
    assigned=set(usage)|set(omitted)
    def ancestors(ref):
        parts=ref.split('.')
        return {'.'.join(parts[:k]) for k in range(2,len(parts))}
    if any(assigned & ancestors(ref) for ref in assigned):
        raise ValueError('Assign or omit either the whole group or its individual members')
    grouped={k:sorted(ref for ref in src if k in ancestors(ref)) for k,v in src.items() if label(v)=='group'}
    missing=sorted(ref for ref in src if not grouped.get(ref) and ref not in assigned and not ancestors(ref)&assigned)
    unmapped=sorted(set(range(1,len(before.slides)+1))-seen)
    write(out/'migration.json',dict(original=read(planfile),used=usage,group_members=grouped,unmapped_objects=missing,
                                    unassigned_pages=unmapped))
    write(out/'resolved.json',plan)
    meta=build(out/'resolved.json',out,skip)
    style=review(template,out/'talk.pptx',plan)
    write(out/'styles.json',style)
    meta['evidence_sha256'].update({k:digest(out/k) for k in ('styles.json','migration.json')})
    if missing or unmapped:
        meta['flags'].append('Unmapped original content: see migration.json')
    if style['changed_parts']:
        meta['flags'].append('Template parts differ: see styles.json')
    if not style['integrity']['size_matches']:
        meta['flags'].append('Page size differs from template')
    if style['integrity']['notes_present']<len(plan['pages']):
        meta['flags'].append('Some slides lack speaker notes')
    if any(not r['layout_matches'] for r in style['pages']):
        meta['flags'].append('Layout mismatch')
    if any(r.get('collisions') for r in style['pages']):
        meta['flags'].append('Overlapping shapes: see styles.json')
    if any(s.get('fit') and s['fit']['overflow_ratio'] and s['fit']['overflow_ratio']>1.08
           for r in style['pages'] for s in r['shapes']):
        meta['flags'].append('Estimated text overflow: see styles.json')
    if any(s['alerts'] for r in style['pages'] for s in r['shapes']):
        meta['flags'].append('Inspect geometry in styles.json')
    write(out/'audit.json',meta)
    print('Missing objects',missing,'unassigned pages',unmapped,'flags',meta['flags'])
    return meta

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('cmd',choices=['scan','apply'])
    parser.add_argument('src')
    parser.add_argument('dest')
    parser.add_argument('index',nargs='?')
    parser.add_argument('--case',help='Honor output_contract.layouts using 1-based page numbers and 0-based layout indices')
    opts=parser.parse_args()
    if opts.cmd=='scan':
        if not opts.index:
            parser.error('scan SOURCE.pptx TARGET.pptx INDEX.json')
        suggest(opts.src,opts.dest,opts.index,opts.case)
    else:
        migrate(opts.src,opts.dest,case=opts.case)
