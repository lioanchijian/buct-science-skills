"""Evidence-backed completion for a locally generated version. Never trust a status field alone."""
from contextlib import redirect_stdout
from pathlib import Path
import io,json,tempfile,zipfile,hashlib,math,re
from pptx import Presentation
from stage import load,save,sha,stage
from slide_review import project
from deck import inspect_export,slideinfo,geometry,sources
from deliver import required_fields


def require(truth,message):
    if not truth:raise ValueError(message)


def same_value(a,b):
    def stable(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
    return stable(a)==stable(b)


def native_parts(src):
    """Ignore container timestamps, compare all package parts including embedded workbooks."""
    from lxml import etree as ET
    result={}
    with zipfile.ZipFile(src) as archive:
        for key in archive.namelist():
            require(key not in result,'duplicate archive part')
            data=archive.read(key)
            if key.lower().endswith('.xlsx'):
                result[key]=native_parts(io.BytesIO(data))
                continue
            if key.endswith('docProps/core.xml'):
                root=ET.fromstring(data)
                for elem in root:
                    if elem.tag.endswith(('}created','}modified')):elem.text=''
                data=ET.tostring(root,method='c14n')
            result[key]=hashlib.sha256(data).hexdigest()
    return result


def confirm_sources(plan,pages,doc):
    for i,(row,pg) in enumerate(zip(pages,doc.slides),1):
        orig=row.get('original_page',i)
        spec=plan['pages'][orig-1] if 'edits' in row else plan['pages'][i-1]
        issues=[]
        refs=sources(spec,issues)
        require(not issues and refs and same_value(refs,row['sources']) and
                all(r.get('quote_check')=='matched' for r in refs),'source location or quote unresolved on page '+str(i))
        require(row['page']==i and all(row[k]==spec[k] for k in ['claim','role','seconds']),
                'plan and page map differ on page '+str(i))
        if 'edits' in row:
            from edit import describe
            actual=describe(pg)
        else:actual=slideinfo(pg)
        require(all(same_value(row[k],v) for k,v in actual.items()),'native slide inventory changed on page '+str(i))
        require(actual['notes'].strip() and row['claim'].strip() and row['role'].strip(),'missing claim, role or notes')
        require(row['seconds']>0 and math.isfinite(row['seconds']),'unreviewed page timing')
        require(not row['issues'],'unresolved issues on page '+str(i)+': '+str(row['issues'])[:220])
        require(same_value(geometry(pg,doc),row['geometry']),'stale geometry')
        from claim_check import inspect_page
        from statement_check import review
        checked=review(row)
        require(same_value(checked,row.get('statement_review',{})),'stale statement evidence on page '+str(i))
        require(not checked['issues'],'page '+str(i)+' statement review '+str(checked['issues'][:2])[:460])
        for rec in inspect_page(row)+row.get('number_review',[]):
            require(rec.get('state')=='quote_token' and rec.get('source_numbers') and
                    rec.get('unit_review') in (None,'converted'),
                    'unverified value, context or unit on page '+str(i)+': '+str(rec.get('literal'))+
                    ' '+str(rec.get('group_review') or rec.get('unit_review') or ''))
        require(not row.get('possible_old_values'),'verify replaced values in other locations')
    require(len(doc.slides)==plan.get('count',len(pages)) and
            sum(r['seconds'] for r in pages)<=plan['budget_s'],'invalid time or page count')


def operation(case,plan):
    """Select the same path during generation and replay. Never ignore edit intent."""
    scripts=Path(__file__).resolve().parent
    pages=plan['pages']
    if 'start' in plan:
        require(plan['start'] and Path(plan['start']).is_file(),'starting presentation unavailable')
        if (scripts/'edit.py').is_file():return 'revise'
        if (scripts/'migrate.py').is_file():return 'migrate'
        raise ValueError('This skill builds from a template. Do not discard a starting presentation.')
    require(not any(key in plan for key in ('sha256','start_sha256','page_order','omit','sparse')) and
            not any(any(k in p for k in ('ops','old_pages','title_from','notes_before')) or
                    any('from' in b or 'native' in b for b in p.get('blocks',[])) for p in pages),
            'Missing starting presentation for edit or migration instructions')
    require(bool(plan.get('template')) and not case.get('start'),'new slides require a template, without a required start')
    contract=case['output_contract']
    for pins in (plan.get('layouts'),contract.get('layouts') if isinstance(contract,dict) else None):
        if pins is None:continue
        require(isinstance(pins,list),'layouts must be an ordered list')
        seen=set()
        for i,pin in enumerate(pins,1):
            page=pin.get('page',i) if isinstance(pin,dict) else i
            idx=pin.get('layout_index') if isinstance(pin,dict) else pin
            require(type(page)==int and 1<=page<=len(pages) and page not in seen and
                    type(idx)==int and idx>=0 and pages[page-1].get('layout')==idx,
                    'Template layout missing, conflicting or duplicated at page '+str(page))
            seen.add(page)
    return 'build'


def reproduce(version,case,work,audit,plan):
    """Reapply the actual plan to original sources without another Office session."""
    fresh=work/'repeat'
    entry=version/'plan.json'
    mode=operation(load(case),plan)
    with redirect_stdout(io.StringIO()):
        if mode=='revise':
            from edit import revise
            baseline=revise(entry,fresh,skip=True)
        elif mode=='migrate':
            from migrate import migrate
            raw=load(version/'migration.json')['original']
            entry=work/'original.json'
            save(entry,raw)
            baseline=migrate(entry,fresh,skip=True,case=case)
        else:
            from deck import build
            baseline=build(entry,fresh,skip=True)
    require(native_parts(version/'talk.pptx')==native_parts(fresh/'talk.pptx'),
            'native output or embedded data differ from the repeat run')
    for name in ('pages.json','migration.json','styles.json','diff.json'):
        if (fresh/name).exists() or (version/name).exists():
            require(name in audit['evidence_sha256'] and same_value(load(version/name),load(fresh/name)),
                    'stage differs from source replay: '+name)
    # Derived image paths are version-local. Check their bytes and all other plan fields.
    def canonical(data):
        import copy
        result=copy.deepcopy(data)
        for page in result['pages']:
            for block in page.get('blocks',[]):
                if 'image' in block:block['image']=sha(Path(block['image']))
        return result
    require(same_value(canonical(plan),canonical(load(fresh/'plan.json'))),'stale or altered resolved plan')
    ignore={'elapsed_s','sha256','preview','evidence_sha256'}
    require(same_value({k:v for k,v in baseline.items() if k not in ignore},
                       {k:v for k,v in audit.items() if k not in ignore}), 'audit differs from source replay')


def review_figures(pg,slide,doc):
    """Compare uncropped opaque picture interiors at their own coordinates."""
    from pdf_api import fitz
    from PIL import Image,ImageChops,ImageStat
    from glyph_regions import shape_frame,corners,bounds
    unit=(pg.rect.width/doc.slide_width,0,0,pg.rect.height/doc.slide_height,0,0)
    def walk(shapes,parent):
        for s in shapes:
            if hasattr(s,'shapes'):
                walk(s.shapes,shape_frame(s,parent))
                continue
            if not hasattr(s,'image'):continue
            m=shape_frame(s,parent)
            require(abs(m[1])+abs(m[2])<.1 and min(m[0],m[3])>0,'inspect rotated or mirrored picture')
            frame=fitz.Rect(bounds(corners(m,(0,0,1,1))))
            with Image.open(io.BytesIO(s.image.blob)) as im:
                w,h=im.size
                src=(round(w*s.crop_left),round(h*s.crop_top),round(w*(1-s.crop_right)),round(h*(1-s.crop_bottom)))
                im=im.convert('RGBA').crop(src)
                require(im.getchannel('A').getextrema()==(255,255),'inspect transparency and clipping')
                target=im.convert('RGB').resize((36,36),Image.BILINEAR)
            pix=pg.get_pixmap(matrix=fitz.Matrix(1.5,1.5),clip=frame,colorspace=fitz.csRGB,alpha=False)
            actual=Image.frombytes('RGB',(pix.width,pix.height),pix.samples).resize((36,36),Image.BILINEAR)
            error=ImageStat.Stat(ImageChops.difference(actual,target).crop((2,2,34,34))).mean
            require(max(error)<14,'picture pixels differ from original location or crop')
    walk(slide.shapes,unit)


def review_render(version,audit,doc,work):
    preview=audit.get('preview')
    for k,page in enumerate((preview or {}).get('pages',[]),1):
        for issue in page.get('unresolved',[]):
            if issue.get('role')=='pdf_ink' and issue.get('hits'):
                hit=issue['hits'][0]
                raise ValueError('Page %d: line crosses digit %s at %s pt. Check the native chart or line.' %
                                 (k,hit['text'],hit['box_pt']))
        low=page.get('legibility',{}).get('low_contrast',[])
        require(not low,'contrast below threshold on page '+str(k)+' '+str(low[:2]))
    require(isinstance(preview,dict) and preview.get('state')=='exported' and preview.get('object_review')=='matched',
            'render missing, incomplete or objects unresolved')
    engine=preview.get('office')
    require(isinstance(engine,str) and re.match(r'^(Microsoft PowerPoint|LibreOffice)\s+\d',engine),
            'unknown rendering engine')
    require(preview.get('pdf')=='talk.pdf' and sha(version/'talk.pdf')==preview.get('sha256') and
            preview.get('deck_sha256')==audit['sha256'],'stale PDF or render source')
    require(len(preview.get('pages',[]))==len(doc.slides)>0,'page count mismatch')
    checked=inspect_export(version/'talk.pdf',work,doc,engine)
    if engine.startswith('LibreOffice'):
        import equation_print
        corners=equation_print.select(load(version/'plan.json'),doc)
        if corners:checked['print_layout']=equation_print.verify(version,corners)
    require(same_value(checked,preview),'re-read PDF, page images or object checks differ from audit')
    from pdf_api import fitz
    with fitz.open(version/'talk.pdf') as pdf:
        for i,sl in enumerate(doc.slides):review_figures(pdf[i],sl,doc)
    for i,(sl,pg) in enumerate(zip(doc.slides,checked['pages']),1):
        require(sha(version/pg['png'])==pg['sha256'] and pg['png']=='page-%03d.png'%i,'page image changed')
        require(all(abs(x-y)<1.2 for x,y in zip(pg['page_pt'],[0,0,doc.slide_width.pt,doc.slide_height.pt])),
                'preview page dimensions differ')
        checks=pg.get('object_checks',[])
        require(not pg['missing_text_candidates'] and not pg.get('unresolved') and
                all(r.get('found') is True and r.get('status')=='matched' for r in checks),
                'unmatched text, chart or native object on page '+str(i))
        require(checks or pg.get('images',0)>0,'no verifiable page content')
        leg=pg['legibility']
        require(not any(leg[k] for k in ('low_contrast','outside','unmeasured')),'unreadable page '+str(i)+' '+str(leg['low_contrast'][:2]))
        # Mixed backgrounds remain explicitly reported and require inspection.
        require(not leg.get('mixed_background'),'ambiguous contrast on page '+str(i))
    return checked


def exceptions(case,version,report,pages,audit):
    """Only a named, cited overlay on a specific pair can be accepted automatically."""
    contract=case['output_contract']
    permission=contract.get('allowed_exceptions',[]) if isinstance(contract,dict) else []
    accepted={}
    def overlap(page,a,b):
        ids=sorted([int(a),int(b)])
        key=(page,*ids)
        if key in accepted:return
        matches=[r for r in permission if isinstance(r,dict) and r.get('code')=='overlap' and
                 r.get('page')==page and sorted(r.get('objects',[]))==ids]
        require(len(matches)==1,'unapproved overlap '+str(key))
        row=matches[0]
        src=row.get('source',{})
        require(str(row.get('reason') or '').strip() and src.get('sha256') and src.get('quote'),
                'missing exception reason or source')
        issues=[]
        refs=sources({'sources':[src]},issues)
        require(not issues and refs[0].get('quote_check')=='matched','exception lacks verifiable authority')
        accepted[key]=row
    for i,pg in enumerate(pages,1):
        for issue in pg['geometry']:
            require(len(issue)==4 and issue[2]=='check overlap','geometry review required: '+str(issue))
            overlap(i,*issue[:2])
    if 'migration.json' in audit['evidence_sha256']:
        migration=load(version/'migration.json')
        require(not migration['unmapped_objects'] and not migration['unassigned_pages'],'unmapped presentation content')
        st=load(version/'styles.json')
        require(st['integrity']['styles_unchanged'] and st['integrity']['size_matches'],'template styles or size changed')
        for row in st['pages']:
            require(row['layout_matches'],'wrong layout')
            for pair in row['collisions']:overlap(row['page'],pair['a'],pair['b'])
            for obj in row['shapes']:
                for alert in obj['alerts']:
                    require(alert.startswith('overlaps shape '),'unresolved placement: '+alert)
                    overlap(row['page'],obj['id'],int(alert.split()[-1]))
    for flag in audit['flags']:
        require(accepted and flag in ('Inspect geometry in styles.json','Overlapping shapes: see styles.json'),
                'unresolved audit flag: '+str(flag))
    for i,slide in enumerate(report['slides'],1):
        t=slide['template']
        require(t['requested_layout']==t['actual_layout'] and t['requested_master']==t['master'] and
                t['theme_palette_and_fonts_match'],'unverified template relationship')
        require(slide['talk']['notes_present'],'missing notes')
        for entry in slide['review']:
            if isinstance(entry,list) and entry in pages[i-1]['geometry']:continue
            if isinstance(entry,dict) and entry.get('alerts') and all(
                    str(s).startswith('overlaps shape ') for s in entry['alerts']) and accepted:continue
            raise ValueError('page '+str(i)+' requires review: '+str(entry)[:160])
    return list(accepted.values())


def certify(casefile,version,work):
    """Return a staged projection and audit only after source, deck and preview agree."""
    casefile=Path(casefile)
    version=Path(version).resolve(strict=True)
    dest=work/'checked-stage'
    case=load(casefile)
    audit=load(version/'audit.json')
    pages=load(version/'pages.json')
    plan=load(version/'plan.json')
    require(audit['artifact']=='talk.pptx' and audit['page_map']=='pages.json' and
            audit['sha256']==sha(version/'talk.pptx'),'presentation audit mismatch')
    conflicts=audit.get('rejected') or audit.get('unexpected_pages')
    if conflicts:
        raise ValueError('rejected or unexpected edits: '+str(conflicts[:2] if isinstance(conflicts,list) else conflicts)[:320])
    if 'fidelity' in audit:
        fid=audit['fidelity']
        require(not fid['workbook_issues'],'Embedded data need review: '+str(fid['workbook_issues'])[:280])
        require(fid['only_touched_changed'] and not fid['protected_changed'],
                'protected slide or workbook changed')
    doc=Presentation(version/'talk.pptx')
    require(len(doc.slides)==len(pages)==len(plan['pages'])>0,'incomplete or duplicate pages')
    with redirect_stdout(io.StringIO()):draft=stage(casefile,version,dest)
    staged=load(dest/'audit.json')
    require(not staged['draft_review']['fill_contract_fields'],'review custom contract fields before completion')
    from order_check import check
    constraints=check(casefile,plan,len(doc.slides))
    confirm_sources(plan,pages,doc)
    from chart_data import verify_deck
    books=verify_deck(doc)
    originals=verify_deck(Presentation(plan['start'])) if plan.get('start') else {}
    preview=review_render(version,audit,doc,work)
    from reading_direction import printed
    directions=printed(version/'talk.pdf',doc,preview,plan,casefile)
    failed=[(page['page'],o['slot'],o['expected'],o['observed']) for page in directions
            for o in page['objects'] if not o['matched']]
    require(not failed,'Printed text direction mismatch (page, slot, expected, observed) '+str(failed[:3]))
    retained=[]
    if any(row.get('retained_values') for row in pages):
        from scope_review import certify_retained
        retained=certify_retained(plan,pages,doc,version,work,audit)
    accepted=exceptions(case,version,staged['slide_review'],pages,audit)
    reproduce(version,casefile,work,audit,plan)
    # Keep the original working draft and unresolved checks. Only this derived copy can be complete.
    evidence=dict(case_sha256=sha(casefile),pptx_sha256=audit['sha256'],pdf_sha256=preview['sha256'],
                  pages=len(pages),plan_sha256=sha(version/'plan.json'),source_replayed=True,
                  source_hashes=sorted({r['sha256'] for pg in pages for r in pg['sources']}),
                  checks=[dict(page=i,sha256=r['sha256'],matched=len(r['object_checks']))
                          for i,r in enumerate(preview['pages'],1)],
                  authorized=accepted,retained=retained,chart_cells=books,source_chart_cells=originals)
    evidence['text_directions']=directions
    if constraints:evidence['order']=constraints
    if 'status' in draft:draft['status']='complete'
    if 'print_layout' in preview:evidence['print_layout']=preview['print_layout']
    if 'exceptions' in draft:
        draft['exceptions']=accepted+[{'page':i,'uncertainty':pg['uncertainty']}
             for i,pg in enumerate(pages,1) if pg.get('uncertainty')]
        if 'print_layout' in preview:draft['exceptions'].append({'viewer_note':preview['print_layout']['limitation']})
    if isinstance(draft.get('compliance_checks'),dict):
        draft['compliance_checks']['verified']=evidence
    draft=project(draft,case['output_contract'])
    return draft,dest,evidence


def select(doc,contract,names):
    """Project optional working references only. Never drop required fields, warnings or limitations."""
    import copy
    output=copy.deepcopy(doc)
    required=set(required_fields(contract))
    if isinstance(contract,list):
        output={k:v for k,v in output.items() if k in required or k=='case_id'}
    for k in ('export_artifact','export','export_file','pdf','pdf_file','exported_pdf'):
        if k not in required and output.get(k)=='presentation.pdf' and 'presentation.pdf' not in names:
            output.pop(k,None)
    def scrub(row,keys):
        if not isinstance(row,dict):return
        for k in keys:
            if isinstance(row.get(k),str) and row[k] not in names:row.pop(k)
    scrub(output.get('compliance_checks'),('audit','mapping','plan'))
    for key in ('slides','page_audit','slide_map'):
        for pg in output.get(key,[]) if isinstance(output.get(key),list) else []:
            if isinstance(pg,dict):scrub(pg.get('render'),('png',))
    for key in ('preview','previews','rendering','render'):
        prev=output.get(key)
        if isinstance(prev,dict):
            scrub(prev,('pdf',))
            for pg in prev.get('pages',[]):scrub(pg,('png',))
    return output


def validate_complete(casefile,version,root,files,doc):
    """Validate the chosen subset against a fresh stage, including attachments kept outside output."""
    require(casefile is not None and version is not None and root is not None,
            'complete requires the generated version directory via --evidence')
    with tempfile.TemporaryDirectory() as tmp:
        expected,dest,proof=certify(casefile,version,Path(tmp))
        case=load(Path(casefile))
        projected=select(expected,case['output_contract'],files)
        require(doc.get('status')=='complete' and projected.get('status')=='complete',
                'use the verified completion state')
        require(all(k in projected and same_value(v,projected[k]) for k,v in doc.items()),
                'result differs from its verified stage, page map or preview')
        require('presentation.pptx' in files,'missing native deliverable')
        require({p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p!=root/'result.json'}==set(files),
                'unlisted attachment in completed output')
        for key in files:
            require(Path(key).name==key and key!='result.json' and (dest/key).is_file() and
                    sha(root/key)==sha(dest/key),'unverified or stale output attachment '+str(key))
    return proof
