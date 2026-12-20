"""Prepare a partial structured handoff, preserving the custom contract for Agent review."""
import json, sys, shutil, hashlib
from pathlib import Path

def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def save(p,data):
    p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def keys(spec):
    if isinstance(spec,list):
        return [s if isinstance(s,str) else s.get('name') for s in spec if isinstance(s,(str,dict))]
    if isinstance(spec,dict):
        return spec.get('required') if isinstance(spec.get('required'),list) else list(spec.get('properties',spec))
    return []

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
    for k,digest in audit.get('evidence_sha256',{}).items():
        if Path(k).name!=k or sha(version/k)!=digest:
            raise ValueError('Stale evidence '+k)
    if len(pages)!=len(plan['pages']) or not pages:
        raise ValueError('Incomplete page inventory')
    if any(dest.iterdir()):
        raise ValueError('Use an empty staging folder to prevent stale outputs')
    shutil.copyfile(version/'talk.pptx',dest/'presentation.pptx')
    for name in ['pages.json','plan.json','diff.json','migration.json','styles.json']:
        if (version/name).is_file():
            shutil.copyfile(version/name,dest/name)
        elif (dest/name).exists():
            raise ValueError('Stale file in delivery directory: '+name)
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
    for i,pg in enumerate(preview.get('pages',[])):
        if pg.get('missing_text_candidates'):
            exc.append({'page':i+1,'verify_text':pg['missing_text_candidates']})
    exc.append('Pending scientific, visual and contract review')
    save(dest/'audit.json',audit)
    data=dict(case_id=c['case_id'],status='partial',editable_source='presentation.pptx',
              export_artifact=pdf,content_map=[{k:pg[k] for k in ('page','role','claim','sources','seconds','uncertainty')} for pg in pages],
              compliance_checks={'audit':'audit.json','mapping':'pages.json','plan':'plan.json',
                                 'n_pages':len(pages),'seconds':sum(pg['seconds'] for pg in pages),
                                 'flags':audit['flags'],'render':preview['state'],'changes':audit['changes']},
              exceptions=exc)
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
             'speaker_notes':speaker,'preview':preview,'slide_count':len(pages)}
    filled=[]
    for k in todo:
        value=None
        for field,names in aliases.items():
            if k in names and derived.get(field) is not None:
                value=derived[field]
                filled.append(k)
                break
        data[k]=value
    if todo:
        exc.append({'fill_contract_fields':todo,'aliased':filled})
    save(dest/'result.json',data)
    print('partial handoff',len(pages),'pages,','missing custom fields',todo,'review items',len(exc))
    return data

if __name__=='__main__':
    if len(sys.argv)!=4:
        raise SystemExit('stage.py CASE.json VERSION_FOLDER OUTPUT_FOLDER')
    stage(*map(Path,sys.argv[1:]))
