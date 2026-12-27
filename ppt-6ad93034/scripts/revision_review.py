"""Separate existing and new contrast observations, without waiving either."""
from collections import Counter
import shutil
from pathlib import Path

def risks(page):
    return page.get('legibility',{}).get('low_contrast',[])

def identity(item):
    return (item.get('text'),tuple(item.get('box_pt',[])),item.get('text_rgb'),
            item.get('estimated_background'),item.get('ratio'),item.get('threshold'))

def compare(pages,audit,reference=None):
    prior=reference.get('pages',[]) if reference else []
    order={x['page']:x['original_page'] for x in audit.get('page_order_map',[])}
    preview=audit.get('preview',{}).get('pages',[])
    result=[]
    for i,page in enumerate(pages,1):
        origin=order.get(i,i)
        checked=origin<=len(prior) and i<=len(preview)
        old=Counter(identity(x) for x in risks(prior[origin-1])) if checked else Counter()
        issues=[]
        if i<=len(preview):
            for item in risks(preview[i-1]):
                key=identity(item)
                status='uncompared'
                if checked:
                    status='new_or_changed'
                    if old[key]:
                        status='also_in_original'
                        old[key]-=1
                issues.append(dict(observation=item,comparison=status))
        result.append(dict(page=i,original_page=origin,touched=i in audit.get('touched_pages',[]),
                           accepted_edits=page.get('edits',[]),review_old_values=page.get('possible_old_values',[]),
                           retained_distinct_values=page.get('retained_values',[]),contrast=issues,
                           group_conflicts=[r for r in page.get('number_review',[]) if r.get('group_review')],
                           statement_conflicts=page.get('statement_review',{}).get('issues',[]),
                           source_checks=page.get('statement_review',{}).get('checks',[]),
                           notes_changed=i in audit.get('fidelity',{}).get('changed_notes_slides',[]),
                           checked_against_render=checked))
    return dict(original_sha256=audit.get('start_sha256'),output_sha256=audit.get('sha256'),
                scope='Review aid only. Existing contrast issues still require review. No implied permission to change protected fields.',
                rejected=audit.get('rejected',[]),unexpected_pages=audit.get('unexpected_pages',[]),pages=result)

def report(version,folder,remaining):
    from deck import read,Presentation,digest
    from scope_review import original_render
    audit=read(version/'audit.json')
    pages=read(version/'pages.json')
    preview=audit.get('preview',{})
    reference=None
    ready=preview.get('state')=='exported' and len(preview.get('pages',[]))==len(pages)
    note='No low contrast observed in the available export' if ready else 'Incomplete export. Contrast not verified.'
    if any(risks(p) for p in preview.get('pages',[])):
        note='Comparison deferred. Preserve time for the final delivery.'
        if remaining>180 and preview.get('state')=='exported' and audit.get('start_sha256'):
            try:
                src=Path(read(version/'plan.json')['start'])
                if digest(src)!=audit['start_sha256']:raise ValueError('original changed')
                ref=folder/'before-edit'
                ref.mkdir()
                copy=ref/'talk.pptx'
                shutil.copyfile(src,copy)
                proof=original_render(copy,ref,Presentation(copy),audit['start_sha256'],preview['office'])
                if proof.get('state')!='exported' or proof.get('office')!=preview.get('office'):
                    raise ValueError('render environment differs')
                reference=proof
                note='Matched original and output by page, text, position, colors and contrast'
            except (ValueError,OSError,RuntimeError,KeyError,TypeError) as exc:
                note='Reference unavailable: '+str(exc)[:180]
    return dict(compare(pages,audit,reference),reference_status=note)
