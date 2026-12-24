"""Guard a cross-run text repair, including an interval and a native table."""
import sys
def reorder(folder):
    p=Presentation()
    for i,k in enumerate([0,1,5],1):
        sl=p.slides.add_slide(p.slide_layouts[k])
        sl.shapes.title.text='Topic '+str(i)
        sl.notes_slide.notes_text_frame.text='Notes '+str(i)
    p.slides[0].shapes.title.click_action.target_slide=p.slides[1]
    src=folder/'original-order.pptx'
    p.save(src)
    note=folder/'order.txt'
    note.write_text('New name',encoding='utf8')
    old=p.slides[1].shapes.title
    plan=dict(case_id='ordering',sparse=True,start=str(src),sha256=digest(src),count=3,budget_s=90,
        audience='Lab',changes=['Move results forward'],page_order=[2,3,1],reorder_reason='Results first',
        pages=[dict(page=2,role='Results',seconds=28,claim='New name',
            sources=[dict(file=str(note),loc='L1',supports='New name')],
            ops=[dict(op='text',id=old.shape_id,before='Topic 2',after='New name',why='Correct heading')])])
    f=folder/'order.json'
    write(f,plan)
    version=folder/'ordered'
    r=revise(f,version,True)
    assert r['touched_pages']==[1] and not r['unexpected_pages']
    assert r['fidelity']['untouched_pages_byte_identical']==[2,3]
    assert [m['original_page'] for m in r['page_order_map']]==[2,3,1]
    slides=Presentation(version/'talk.pptx').slides
    assert [notes(sl) for sl in slides]==['Notes 2','Notes 3','Notes 1']
    assert [sl.shapes.title.text for sl in slides]==['New name','Topic 3','Topic 1']
    assert slides[2].shapes.title.click_action.target_slide.slide_id==slides[0].slide_id
    write(folder/'case.json',dict(case_id='ordering',output_contract={}))
    dest=folder/'review-order'
    stage(folder/'case.json',version,dest)
    review=read(dest/'audit.json')['slide_review']['slides']
    assert [v['source_pages'] for v in review]==[[2],[3],[1]]
    assert [v['talk']['seconds'] for v in review]==[28,None,None]
    assert all(v['template']['requested_layout']==v['template']['actual_layout'] for v in review)
    assert [v['changed_xml'] for v in review]==[True,False,False]
    assert [v['changed'] for v in read(dest/'diff.json')]==[True,False,False]
    rerun=folder/'rerun'
    revise(dest/'plan.json',rerun,True)
    assert read(rerun/'plan.json')['reviewed_pages']==[2]
    assert read(rerun/'pages.json')==read(dest/'pages.json')
    for invalid in ([1,2],[3,3,1],[True,2,3],[3,2,0]):
        write(f,dict(plan,page_order=invalid))
        try:revise(f,folder/'invalid',True)
        except ValueError as e:assert 'page_order' in str(e)
        else:raise AssertionError('Invalid order accepted')
    assert not (folder/'invalid').exists()
    print('PASS slide IDs, notes, internal link, per-page diff, sparse timing and invalid permutations')

if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B check_spans.py')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
from edit import *
from claim_check import inspect_page
from stage import stage


def sample(folder):
    p=Presentation()
    sl=p.slides.add_slide(p.slide_layouts[6])
    box=sl.shapes.add_textbox(Pt(40),Pt(50),Pt(450),Pt(80))
    para=box.text_frame.paragraphs[0]
    for i,txt in enumerate(['95% CI 4.1-','7.','6',' mg']):
        run=para.add_run()
        run.text=txt
        run.font.bold=(i==1)
    table=sl.shapes.add_table(1,1,Pt(60),Pt(190),Pt(300),Pt(90))
    tf=table.table.cell(0,0).text_frame
    for txt in ['n = 1','20',' trials']:
        tf.paragraphs[0].add_run().text=txt
    sl.notes_slide.notes_text_frame.text='The upper limit was 7.6 mg'
    p.save(folder/'original.pptx')
    patch_slide(sl,dict(id=box.shape_id,op='text',why='Correct upper limit',before='7.6',after='8.2'))
    patch_slide(sl,dict(id=table.shape_id,op='cell',cell=[0,0],why='Correct n',before='120',after='1024'))
    p.save(folder/'edited.pptx')
    a,b=Presentation(folder/'edited.pptx').slides[0].shapes
    assert a.text=='95% CI 4.1-8.2 mg'
    assert [r.font.bold for r in a.text_frame.paragraphs[0].runs]==[False,True,False,False]
    assert b.table.cell(0,0).text=='n = 1024 trials'
    info=dict(slideinfo(sl),page=1,claim='The upper limit was 8.2 mg',sources=[])
    attach_numbers([info])
    assert check_old_values(folder/'original.pptx',[info],{1})==1
    assert info['possible_old_values'][0]['remaining']==['notes']
    for text,old in [('54.1 mg','4.1'),('change -4.2 mg','4.2'),('1.2e-03','03'),('3,200','200')]:
        a.text=text
        try:replace_text(a.text_frame,dict(before=old,after='9'))
        except ValueError:assert a.text==text
        else:raise AssertionError(text)
    print('PASS across-run interval and table round trip, style retention, four unsafe edits refused')
    print('PASS residual value in notes flagged without replacing the text')


def groups(folder):
    p=Presentation()
    sl=p.slides.add_slide(p.slide_layouts[6])
    group=sl.shapes.add_group_shape()
    inner=group.shapes.add_group_shape()
    member=inner.shapes.add_textbox(Pt(20),Pt(50),Pt(160),Pt(35))
    member.text='Yield 41%'
    p.slides.add_slide(p.slide_layouts[6]).shapes.add_textbox(Pt(20),Pt(60),Pt(260),Pt(38)).text='Do not edit'
    src=folder/'group.pptx'
    p.save(src)
    note=folder/'correction.txt'
    note.write_text('Yield 42%',encoding='utf8')
    plan=dict(case_id='revision',sparse=True,start=str(src),sha256=digest(src),count=2,budget_s=60,
              audience='Lab',changes=['Correct yield'],pages=[dict(page=1,role='Results',seconds=25,
              claim='Yield 42%',notes='Yield 42%',sources=[dict(file=str(note),loc='L1',supports='Yield',quote='Yield 42%')],
              ops=[dict(op='text',id=member.shape_id,before='41%',after='42%',why='Revised value')])])
    write(folder/'edit.json',plan)
    audit=revise(folder/'edit.json',folder/'v2',True)
    assert not audit['rejected'] and audit['touched_pages']==[1]
    assert audit['fidelity']['untouched_pages_byte_identical']==[2]
    assert audit['fidelity']['added_note_themes'] and not audit['fidelity']['protected_changed']
    assert 'Master/layout/theme changed' not in audit['flags']
    out=Presentation(folder/'v2/talk.pptx')
    assert out.slides[0].shapes[0].shapes[0].shapes[0].text=='Yield 42%'
    assert out.slides[0].has_notes_slide and not out.slides[1].has_notes_slide
    write(folder/'case.json',dict(case_id='revision',output_contract={}))
    stage(folder/'case.json',folder/'v2',folder/'handoff')
    assert read(folder/'handoff/audit.json')['slide_review']['total_s'] is None
    print('PASS nested group, sparse patch, original page 2 byte identity, new notes and unknown total timing')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as work:
        sample(Path(work))
        groups(Path(work))
        reorder(Path(work))
