"""Prepare a partial structured handoff, preserving the custom contract for Agent review."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
import json, shutil, hashlib
from pathlib import Path
from deliver import required_fields
from slide_review import summary, project

def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def save(p,data):
    p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def keys(spec):
    required=list(dict.fromkeys(required_fields(spec)))
    if required or isinstance(spec,list):
        return required
    if isinstance(spec,dict):
        if any(k in spec for k in ('required','fields','properties','required_fields','required_keys')):
            return []
        return spec.get('required') if isinstance(spec.get('required'),list) else list(spec.get('properties',spec))
    return []

def verified_inputs(plan,pages,audit):
    seen={}
    def check(name,digest,tag):
        p=Path(name)
        if p not in seen: seen[p]=sha(p) if p.is_file() else None
        if not digest or digest!=seen[p]:
            raise ValueError('Missing or changed '+tag+' '+p.name+'; restore the cited revision or rebuild')
        return digest
    for i,pg in enumerate(pages,1):
        if pg['page']!=i: raise ValueError('Page order changed')
        if not pg['sources']: raise ValueError('Missing sources on page '+str(i))
        for row in pg['sources']:
            if row.get('sha256'):
                check(row['file'],row['sha256'],'source p.'+str(i))
            elif not any('Missing source' in item for item in pg['issues']):
                raise ValueError('Unverified source on page '+str(i))
    if audit.get('template_sha256'):
        check(plan['template'],audit['template_sha256'],'template')
    if plan.get('start'):
        check(plan['start'],audit.get('start_sha256') or plan.get('start_sha256'),'starting deck')
    assets={}
    rejected={(e['page'],e['op']) for e in audit.get('rejected',[])}
    def include(item,key,expected):
        path=Path(item[key])
        if not path.is_file() or sha(path) not in expected:
            raise ValueError('Image no longer matches the saved presentation: '+path.name)
        fingerprint=sha(path)
        suffix=path.suffix.lower()
        if suffix not in {'.jpg','.jpeg','.png','.gif','.bmp','.tif','.tiff','.wmf','.emf'}:
            raise ValueError('Unsupported image suffix '+suffix)
        filename='figure-'+fingerprint[:20]+suffix
        assets[filename]=(path,fingerprint)
        item[key]=filename
    for i,(pg,actual) in enumerate(zip(plan['pages'],pages),1):
        # A revision plan may carry ignored blocks inherited from an earlier build.
        if 'edits' not in actual:
            hashes=[s.get('image_sha256') for s in actual['shapes'] if s.get('image_sha256')]
            pending=[b for b in pg['blocks'] if 'image' in b]
            for b,expected in zip(pending,hashes):
                include(b,'image',{expected})
            if len(pending)>len(hashes): raise ValueError('Missing embedded page image')
        else:
            pg.pop('blocks',None)
            applied=iter(actual['edits'])
            for j,op in enumerate(pg.get('ops',[])):
                if (i,j) in rejected: continue
                action=next(applied,None)
                if not action or action['op']!=op['op'] or action['id']!=op['id']:
                    raise ValueError('Edit record mismatch')
                if op['op']=='picture':
                    include(op,'after',{action['new']['sha256']})
                    op.setdefault('caption',action['new']['name'])
                    op.setdefault('alt',action['new']['alt'])
    return assets


def stage(case,version,dest):
    c=load(case)
    audit=load(version/'audit.json')
    pages=load(version/'pages.json')
    plan=load(version/'plan.json')
    if c['case_id']!=audit['case_id'] or c['case_id']!=plan['case_id']:
        raise ValueError('Wrong case or revision')
    dest.mkdir(parents=True,exist_ok=True)
    if dest.resolve()==version.resolve():
        raise ValueError('Use separate working and delivery folders')
    if sha(version/'talk.pptx')!=audit['sha256']:
        raise ValueError('Stale slide audit')
    if not {'plan.json','pages.json'}<=set(audit.get('evidence_sha256',{})):
        raise ValueError('Missing evidence digest')
    for k,digest in audit.get('evidence_sha256',{}).items():
        if Path(k).name!=k or sha(version/k)!=digest:
            raise ValueError('Stale evidence '+k)
    if len(pages)!=len(plan['pages']) or not pages:
        raise ValueError('Incomplete page inventory')
    if any(dest.iterdir()):
        raise ValueError('Use an empty staging folder to prevent stale outputs')
    display=plan
    mapping=audit.get('page_order_map')
    if mapping:
        order=plan.get('page_order')
        if not (order==[p['original_page'] for p in mapping]==[p['original_page'] for p in pages]
                and sorted(order)==list(range(1,len(pages)+1))):
            raise ValueError('Slide order map mismatch')
        display=dict(plan,pages=[plan['pages'][i-1] for i in order])
        if plan.get('sparse'):
            display['reviewed_pages']=[n for n,i in enumerate(order,1) if i in plan['reviewed_pages']]
    assets=verified_inputs(display,pages,audit)
    preview=audit['preview']
    if preview.get('pdf'):
        if preview['pdf']!='talk.pdf' or not (version/'talk.pdf').is_file() or sha(version/'talk.pdf')!=preview.get('sha256'):
            raise ValueError('Stale or missing PDF')
        if preview['state']=='exported' and len(preview.get('pages',[]))!=len(pages):
            raise ValueError('Preview page count mismatch')
        for i,item in enumerate(preview.get('pages',[]),1):
            if item['png']!='page-%03d.png'%i or sha(version/item['png'])!=item['sha256']:
                raise ValueError('Stale preview page '+str(i))
    shutil.copyfile(version/'talk.pptx',dest/'presentation.pptx')
    for name in ['pages.json','diff.json','migration.json','styles.json']:
        if name in audit['evidence_sha256']:
            shutil.copyfile(version/name,dest/name)
        elif (dest/name).exists():
            raise ValueError('Stale file in delivery directory: '+name)
    audit['asset_sha256']={}
    for name,(src,fingerprint) in assets.items():
        shutil.copyfile(src,dest/name)
        if sha(dest/name)!=fingerprint: raise ValueError('Image changed during copy')
        audit['asset_sha256'][name]=fingerprint
    save(dest/'plan.json',plan)
    plan=display
    audit['original_plan_sha256']=audit['evidence_sha256']['plan.json']
    audit['evidence_sha256']['plan.json']=sha(dest/'plan.json')
    audit['artifact']='presentation.pptx'
    pdf=None
    exc=[]
    preview=audit['preview']
    if preview.get('pdf') and (version/preview['pdf']).is_file() and sha(version/preview['pdf'])==preview.get('sha256'):
        pdf='presentation.pdf'
        shutil.copyfile(version/preview['pdf'],dest/pdf)
        preview['pdf']=pdf
        for item in preview.get('pages',[]):
            if Path(item['png']).name!=item['png'] or sha(version/item['png'])!=item.get('sha256'):
                raise ValueError('Stale preview')
            shutil.copyfile(version/item['png'],dest/item['png'])
    elif preview.get('pdf'):
        raise ValueError('Stale or missing PDF')
    elif (dest/'presentation.pdf').exists():
        raise ValueError('Old preview remains. Use clean staging folder.')
    if not pdf or preview['state']!='exported':
        exc.append({'render':preview['state'],'reason':preview.get('reason','Check PDF')})
    exc+=audit.get('flags',[])
    exc+=[{'rejected_edit':r} for r in audit.get('rejected',[])]
    for i,pg in enumerate(pages):
        for key in ('issues','geometry','uncertainty'):
            if pg.get(key):
                exc.append({'page':i+1,key:pg[key]})
        pending=[r['literal'] for r in pg.get('number_review',[]) if r['state']!='quote_token']
        if pending: exc.append({'page':i+1,'verify_numbers':pending})
    for i,pg in enumerate(preview.get('pages',[])):
        if pg.get('missing_text_candidates'):
            exc.append({'page':i+1,'verify_text':pg['missing_text_candidates']})
    exc.append('Pending scientific, visual and contract review')
    review=summary(plan,pages,audit,dest)
    audit['slide_review']=review
    data=dict(case_id=c['case_id'],status='partial',editable_source='presentation.pptx',
              slides=review['slides'],slide_count=len(pages),
              export_artifact=pdf,content_map=[{k:pg[k] for k in ('page','role','claim','sources','seconds','uncertainty')} for pg in pages],
              compliance_checks={'audit':'audit.json','mapping':'pages.json','plan':'plan.json',
                                 'n_pages':len(pages),'seconds':review['total_s'],
                                 'flags':audit['flags'],'render':preview['state'],'changes':audit['changes']},
              exceptions=exc)
    if plan.get('sparse'):
        for row in data['content_map']:
            if row['page'] not in plan['reviewed_pages']:row['seconds']=None
    required=[k for k in keys(c.get('output_contract')) if k]
    todo=[k for k in required if k not in data]
    speaker={str(pg['page']):pg.get('notes','') for pg in pages}
    aliases={
        'editable_source':('presentation','presentation_file','presentation_path','deck','deck_file','deck_path','pptx','pptx_file','slides_file','output_deck'),
        'export_artifact':('export','export_file','pdf','pdf_file','exported_pdf'),
        'content_map':('evidence_map','evidence','slide_sources','source_map','source_index','sources'),
        'speaker_notes':('notes','presenter_notes','notes_summary','slide_notes'),
        'preview':('previews','rendering','render'),
        'slide_count':('page_count','num_slides','slides_count','n_pages'),
    }
    derived={'editable_source':data['editable_source'],'export_artifact':pdf,'content_map':data['content_map'],
             'page_audit':review['slides'],'slide_map':review['slides'],
             'speaker_notes':speaker,'preview':preview,'slide_count':len(pages)}
    filled=[]
    for k in todo:
        value=derived.get(k)
        if value is not None: filled.append(k)
        for field,names in aliases.items():
            if k in names and derived.get(field) is not None:
                value=derived[field]
                filled.append(k)
                break
        data[k]=value
    todo=[k for k in todo if k not in filled]
    contract=c.get('output_contract')
    data=project(data,contract)
    if 'case_id' not in data:
        raise ValueError('Closed schema omits case_id. Check official contract before delivery.')
    if todo: exc.append({'fill_contract_fields':todo,'aliased':filled})
    if 'exceptions' in data: data['exceptions']=project(exc,contract.get('properties',{}).get('exceptions')) if isinstance(contract,dict) else exc
    audit['draft_review']={'status':'partial','fill_contract_fields':todo,'exceptions':exc}
    save(dest/'audit.json',audit)
    save(dest/'result.json',data)
    print('partial handoff',len(pages),'pages,','missing custom fields',todo,'review items',len(exc))
    return data

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Verify a version and stage the presentation for review.')
    parser.add_argument('case',type=Path)
    parser.add_argument('version',type=Path)
    parser.add_argument('handoff',type=Path)
    args=parser.parse_args()
    stage(args.case,args.version,args.handoff)
