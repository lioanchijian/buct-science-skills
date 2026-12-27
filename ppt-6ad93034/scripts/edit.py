"""Apply guarded local edits to an existing presentation. See references/edit.md."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
from deck import *
from opc_audit import ensure_private,changed_owners,audit_workbooks
from difflib import unified_diff
from io import BytesIO
from collections import Counter,defaultdict
import posixpath
from claim_check import numbers,display_text


from scope_review import classify as check_old_values

def view(obj):
    if obj.has_chart:
        return describe_chart(obj.chart)
    if hasattr(obj,'image'):
        nv=obj._element.find('.//'+qn('p:cNvPr'))
        return dict(sha256=hashlib.sha256(obj.image.blob).hexdigest(),name=obj.name,
                    alt=nv.get('descr','') if nv is not None else '',crop=[
                    obj.crop_left,obj.crop_top,obj.crop_right,obj.crop_bottom])
    return text_of(obj)

def walk(shapes):
    for shape in shapes:
        yield shape
        if hasattr(shape,'shapes'):yield from walk(shape.shapes)


def describe(sl):
    data=slideinfo(sl)
    def enrich(shapes,items,path):
        for shape,d in zip(shapes,items):
            d['value']=view(shape)
            d['object_path']=path+[shape.shape_id]
            if 'group' in d:enrich(shape.shapes,d['group'],d['object_path'])
    enrich(sl.shapes,data['shapes'],[])
    return data

def compare(before,after):
    a=Presentation(before)
    b=Presentation(after)
    def pages(p):return {i:str(sl.part.partname).lstrip('/') for i,sl in enumerate(p.slides,1)}
    pa,pb=pages(a),pages(b)
    left,right=parts(before),parts(after)
    deps=changed_owners(before,after,pa,pb,[k for k in left.keys()|right.keys() if left.get(k)!=right.get(k)])
    bad=audit_workbooks(b,pb)
    out=[]
    for i in range(max(len(a.slides),len(b.slides))):
        def dump(p):
            if i>=len(p.slides):
                return []
            return json.dumps(describe(p.slides[i]),ensure_ascii=False,indent=2).splitlines()
        diff=list(unified_diff(dump(a),dump(b),fromfile='before',tofile='after',lineterm=''))
        delta=[k for k,owners in sorted(deps.items()) if i+1 in owners]
        out.append(dict(page=i+1,changed=bool(diff or delta),delta=diff,parts=delta,workbook_issues=bad.get(pb.get(i+1),[])))
    return out

def replace_text(tf,op):
    old=op['before']
    if not old or tf.text.count(old)!=1:
        raise ValueError('Expected exactly one text match')
    start=tf.text.index(old)
    end=start+len(old)
    # Check against the complete field, including numbers split across runs.
    # In 4.1-7.6, the ASCII hyphen is a separator. Preserve signs on
    # negative measurements and on the exponent of scientific notation.
    numeric=r'(?:(?<!\d)-|[+−])?(?:(?:\d{1,3}(?:[,\u00a0\u2009\u202f\u2007]\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?'
    for hit in re.finditer(numeric,tf.text):
        if hit.start()<start<hit.end() or hit.start()<end<hit.end():
            raise ValueError('Partial numeric match. Supply the complete number or full field.')
    if tf.text[start:start+1]=='-' and start and tf.text[start-1].isdigit() and not op['after'].startswith('-'):
        raise ValueError('Keep the range separator or replace the full range')
    if not any(c in old+op['after'] for c in '\r\n\v'):
        for para in tf.paragraphs:
            pos=para.text.find(old)
            if pos<0: continue
            # A field or explicit break is not part of the run list.
            runs=para.runs
            if ''.join(r.text for r in runs)!=para.text: break
            cursor=0
            spans=[]
            for run in runs:
                lo,hi=max(pos-cursor,0),min(pos+len(old)-cursor,len(run.text))
                if hi>lo: spans.append((run,lo,hi))
                cursor+=len(run.text)
            if len(spans)>1:
                def paint(run):
                    p=run._r.find(qn('a:rPr'))
                    if p is None: return b''
                    p=ET.fromstring(ET.tostring(p))
                    for key in ('dirty','smtClean','err'):p.attrib.pop(key,None)
                    return ET.tostring(p,method='c14n') if len(p) or p.attrib else b''
                replacement=op['after']
                if len(replacement)!=len(old) and len({paint(run) for run,_,_ in spans})!=1:
                    break
                chunks=[]
                for idx,(run,lo,hi) in enumerate(spans):
                    n=hi-lo if idx<len(spans)-1 else len(replacement)
                    chunks.append((run,run.text[:lo]+replacement[:n]+run.text[hi:]))
                    replacement=replacement[n:]
                expected=tf.text[:start]+op['after']+tf.text[end:]
                for run,txt in chunks:run.text=txt
                if tf.text!=expected:raise ValueError('Text changed outside intended range')
                return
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
    candidates=[s for s in walk(sl.shapes) if s.shape_id==op['id']]
    if len(candidates)>1:raise ValueError('Ambiguous shape ID within the page')
    target=candidates[0] if candidates else None
    if target is None or not op.get('why'):
        raise ValueError('Check target id and give edit reason')
    before=view(target)
    kind=op['op']
    ledger=None
    if kind in ('text','cell') and not all(isinstance(op[k],str) for k in ('before','after')):
        raise ValueError('Text and cell edits require text strings')
    if kind=='text':
        if not target.has_text_frame: raise ValueError('Expected text shape')
        replace_text(target.text_frame,op)
    elif kind in ('cell','cell_fill'):
        rc=op.get('cell')
        if (not target.has_table or not isinstance(rc,(list,tuple)) or len(rc)!=2
                or any(type(x) is not int or x<0 or x>=n for x,n in zip(rc,(len(target.table.rows),len(target.table.columns))))):
            raise ValueError('Cell index outside table')
        cell=target.table.cell(*op['cell'])
        if cell.is_spanned:
            raise ValueError('Edit the merge origin')
        if kind=='cell_fill':
            from pptx.dml.color import RGBColor
            if not isinstance(op['before'],str) or not op['before'].strip() or cell.text!=op['before']:
                raise ValueError('Table cell text differs from approved fill target')
            if not isinstance(op['after'],str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}',op['after']):
                raise ValueError('Supply a six-digit RGB cell fill')
            prop=cell._tc.find(qn('a:tcPr'))
            prior=[] if prop is None else [n for n in prop if n.tag.rsplit('}',1)[-1].endswith('Fill')]
            if len(prior)>1 or any(n.tag!=qn('a:solidFill') for n in prior):
                raise ValueError('Preserve complex cell fills for manual editing')
            old=ET.tostring(prior[0],method='c14n').decode() if prior else 'inherited'
            new=op['after'][1:].upper()
            cell.fill.solid()
            cell.fill.fore_color.rgb=RGBColor.from_string(new)
            color=cell._tc.find(qn('a:tcPr')+'/'+qn('a:solidFill'))
            if old==ET.tostring(color,method='c14n').decode():
                raise ValueError('The requested cell fill is already set')
            return dict(id=target.shape_id,why=op['why'],op=kind,old=before,new=view(target),
                        cell=list(rc),old_fill=old,new_rgb=new)
        replace_text(cell.text_frame,op)
    elif kind in ('chart','point'):
        from chart_patch import point,patch_values,validate_rebuild
        if (not target.has_chart or (kind=='chart' and op['before']!=before) or len(target.chart.plots)!=1 or 'categories' not in before
                or (before.get('data_labels') or {}).get('manual')):
            raise ValueError('Chart mismatch or unsupported combination chart')
        c=point(before,op) if kind=='point' else op['after']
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
        names=[s['name'] for s in before['series']]
        ordinary=(list(c['categories'])==list(before['categories']) and list(c['series'])==names and
                  all(c.get('formats',{}).get(s['name'],s['number_format'])==s['number_format'] for s in before['series']))
        if not ordinary:validate_rebuild(target.chart_part)
        ensure_private(sl,target)
        if ordinary:
            ledger=patch_values(target.chart_part,before,c)
        else:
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
        if target._element.getparent().tag==qn('p:grpSp'):
            # The coordinates of a group member are local to that group.
            x,y,w,h=target.left,target.top,target.width,target.height
        else:x,y,w,h=picture_area(sl,target,iw,ih,op.get('area')=='frame')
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
    row=dict(id=target.shape_id,why=op['why'],op=kind,old=before,new=view(target))
    if ledger:row['workbook']=ledger
    return row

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
    deps=changed_owners(before,after,page_slide,page_slide,changed)
    changed_pages={owners[k] for k in changed if k in owners}|{i for group in deps.values() for i in group}
    parsed=Presentation(after)
    problems=audit_workbooks(parsed,{i:str(sl.part.partname).lstrip('/') for i,sl in enumerate(parsed.slides,1)})
    unknown=[k for k in changed if k.startswith(('ppt/slides/','ppt/notesSlides/')) and k not in owners]
    protected_changed=[k for k in changed if re.match(r'ppt/(slideMasters|slideLayouts|theme)/',k)]
    added_note_themes=[]
    additions={k for k in protected_changed if k not in a and k.startswith('ppt/theme/')}
    if additions:
        refs=defaultdict(set)
        with zipfile.ZipFile(after) as z:
            for path in z.namelist():
                if not path.endswith('.rels'):continue
                for rel in ET.fromstring(z.read(path)):
                    target=rel.get('Target','')
                    part=posixpath.normpath(posixpath.join(posixpath.dirname(posixpath.dirname(path)),target)).lstrip('/')
                    if part in additions:refs[part].add(path)
        added_note_themes=sorted(k for k,v in refs.items() if v and all(
            owner.startswith('ppt/notesMasters/_rels/') and owner not in a for owner in v))
        protected_changed=[k for k in protected_changed if k not in added_note_themes]
    media=[k for k in changed if k.startswith('ppt/media/')]
    return dict(changed_parts=changed,changed_slides=changed_slides,changed_notes_slides=changed_notes,
                unknown_slide_parts=unknown,protected_changed=protected_changed,media_changed=media,
                added_note_themes=added_note_themes,
                changed_relationship_pages=changed_relations,
                untouched_pages_byte_identical=sorted(set(page_slide)-set(touched)-changed_pages),
                part_owners=deps,workbook_issues=problems,
                only_touched_changed=changed_pages<=set(touched) and not unknown and not problems)

def reorder_archive(path,order,index):
    """Change only the order of the presentation's slide references, then reopen and compare."""
    part='ppt/presentation.xml'
    before=parts(path)
    tmp=path.with_suffix('.reordered.pptx')
    with zipfile.ZipFile(path) as src:
        root=ET.fromstring(src.read(part))
        if any(ET.QName(e).localname in ('sectionLst','custShowLst') for e in root.iter() if isinstance(e.tag,str)):
            raise ValueError('Review sections and custom slide shows before reordering')
        seq=root.find(qn('p:sldIdLst'))
        refs=list(seq)
        if len(refs)!=len(order) or any(x.tag!=qn('p:sldId') for x in refs):
            raise ValueError('Slide reference inventory differs')
        ids=[int(refs[n-1].get('id')) for n in order]
        if len(set(ids))!=len(ids):raise ValueError('Duplicate slide IDs')
        seq[:]=[refs[n-1] for n in order]
        with zipfile.ZipFile(tmp,'x') as out:
            for item in src.infolist():
                content=(ET.tostring(root,encoding='UTF-8',xml_declaration=True,standalone=True)
                         if item.filename==part else src.read(item.filename))
                out.writestr(item,content)
    after=parts(tmp)
    if set(before)!=set(after) or any(after[k]!=v for k,v in before.items() if k!=part):
        raise ValueError('Reordering changed a slide or a relationship')
    result=Presentation(tmp)
    for old,slide,expected_id in zip(order,result.slides,ids):
        expected=index[old-1]
        if slide.slide_id!=expected_id or any(expected[k]!=v for k,v in describe(slide).items()):
            raise ValueError('Slide identity, notes or objects moved incorrectly')
    tmp.replace(path)
    return result,ids


def revise(planfile,output,skip=False):
    start=time.monotonic()
    plan=read(planfile)
    src=Path(plan['start'])
    if digest(src)!=plan['sha256']:
        raise ValueError('Wrong source revision')
    p=Presentation(src)
    original=list(range(1,len(p.slides)+1))
    order=plan.get('page_order',original)
    if not (isinstance(order,list) and all(type(n) is int for n in order) and sorted(order)==original):
        raise ValueError('page_order must be a permutation of all original pages, numbered from 1')
    if order!=original and not str(plan.get('reorder_reason') or '').strip():
        raise ValueError('Record the authorized reason for the new page order')
    entries=plan['pages']
    if plan.get('sparse') is True:
        by_page={q['page']:q for q in entries}
        if not entries or len(entries)!=len(by_page) or any(type(i)!=int or not 1<=i<=len(p.slides) for i in by_page):
            raise ValueError('Supply distinct original page numbers for sparse revision')
        original_count=len(p.slides)
        if 'reviewed_pages' in plan:
            reviewed=plan['reviewed_pages']
            if (not isinstance(reviewed,list) or not reviewed or any(type(i)!=int or i not in by_page for i in reviewed)
                    or len(set(reviewed))!=len(reviewed)):
                raise ValueError('Invalid sparse review inventory')
            for page in set(by_page)-set(reviewed):
                row=by_page[page]
                if row.get('role')!='unchanged' or row.get('ops') or row.get('notes') or row.get('seconds')!=0:
                    raise ValueError('Unreviewed page has new edits or timing')
                del by_page[page]
        entries=plan['pages']=[by_page.get(i,dict(page=i,role='unchanged',claim='',seconds=0,
            sources=[dict(file=str(src),loc='slide '+str(i),supports='Unchanged original page only')],
            uncertainty=['Unedited page. Timing and scientific interpretation not assessed.']))
            for i in range(1,original_count+1)]
        plan['reviewed_pages']=sorted(by_page)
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
    restored=Presentation(f)
    page_slide={};page_notes={}
    for item,sl in zip(index,restored.slides):
        item.update(describe(sl),geometry=geometry(sl,restored))
        page_slide[item['page']]=str(sl.part.partname).lstrip('/')
        page_notes[item['page']]=str(sl.notes_slide.part.partname).lstrip('/') if sl.has_notes_slide else None
        last={op['id']:op for op in item['edits']}
        for edit in item['edits']:
            if edit['op']=='cell_fill':
                shape=next(s for s in walk(sl.shapes) if s.shape_id==edit['id'])
                if str(shape.table.cell(*edit['cell']).fill.fore_color.rgb)!=edit['new_rgb']:
                    raise ValueError('Approved cell fill changed during save')
        for shape in walk(sl.shapes):
            op=last.get(shape.shape_id)
            if op and op['new']!=view(shape):
                raise ValueError('Object changed during save: '+str(shape.shape_id))
    number_summary=attach_numbers(index)
    number_summary['possible_old_values']=check_old_values(src,index,expected,plan)
    number_summary['check_context']=sum(n['state']=='check_context' for pg in index for n in pg['number_review'])
    write(out/'plan.json',plan)
    unexpected=[c['page'] for c in changes if c['changed'] and c['page'] not in expected]
    flags=[]
    if plan.get('sparse') and len(plan['reviewed_pages'])<len(index):
        flags.append('Sparse revision. Timing for unedited pages is unknown, not zero.')
    if rejected:
        flags.append('Rejected edits: '+', '.join(str(r['page']) for r in rejected))
    if unexpected:
        flags.append('Unexpected page changes')
    if any(not c['changed'] and c['page'] in expected for c in changes):
        flags.append('Intended edit did not change the audited page')
    mapping=[]
    if order!=original:
        restored,ids=reorder_archive(f,order,index)
        position={old:i for i,old in enumerate(order,1)}
        def remap(obj):
            obj['original_page']=obj['page']
            obj['page']=position[obj['original_page']]
        for old in order:
            item=index[old-1]
            remap(item)
            remap(changes[old-1])
            for warning in item.get('possible_old_values',[]):
                for record in warning['removed_from']:
                    if 'original_page' not in record:remap(record)
            mapping.append(dict(page=position[old],original_page=old,slide_id=ids[position[old]-1]))
        for problem in rejected:remap(problem)
        index=[index[old-1] for old in order]
        changes=[changes[old-1] for old in order]
        expected={position[i] for i in expected}
        unexpected=sorted(position[i] for i in unexpected)
        page_slide={position[k]:v for k,v in page_slide.items()}
        page_notes={position[k]:v for k,v in page_notes.items()}
        flags.append('Review literal page numbers, outline, cross-references and transition order.')
    write(out/'pages.json',index)
    write(out/'diff.json',changes)
    fid=fidelity(src,f,expected,page_slide,{k:v for k,v in page_notes.items() if v})
    original_styles=protected(src)
    final_styles=protected(f)
    if any(final_styles.get(k)!=v for k,v in original_styles.items()) or fid['protected_changed']:
        flags.append('Master/layout/theme changed')
    if not fid['only_touched_changed']:
        flags.append('Check slide dependencies or embedded workbooks in fidelity')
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
                  rejected=rejected,fidelity=fid,number_review=number_summary,page_order_map=mapping,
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
