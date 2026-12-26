"""Isolated synthetic test. No official files."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B demo.py [NEW_FOLDER]')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
import tempfile
from deck import *

def fixture(d):
    from PIL import Image
    base=d/'demo.pptx'
    p=Presentation()
    p.slides.add_slide(p.slide_layouts[0]).shapes.title.text='remove this example'
    p.save(base)
    excerpt=d/'excerpt.txt'
    excerpt.write_text('Trial A: blue 4 ms, red 7 ms. One run.',encoding='utf8')
    image=d/'sample.png'
    Image.new('RGB',(200,80),'steelblue').save(image)
    source=dict(file=str(excerpt),loc='line 1',quote='blue 4 ms',supports='raw duration')
    pages=[dict(role='result',title='One observed run',claim='Times are descriptive only',
            seconds=15,notes='Compare the two durations, then ask about repeatability.',
            sources=[source],layout=3,blocks=[
                dict(slot=1,table=[['Group','Trial A (ms)'],['blue','4'],['red','7']],pt=17),
                dict(slot=2,text='Trial A\nSingle run only\nSource: excerpt, line 1')]),
           dict(role='scope',title='Only a test image',claim='No measurement from pixels',
            seconds=10,notes='The rectangle only tests image fit.',sources=[source],
            layout=3,blocks=[dict(slot=1,image=str(image),caption='Synthetic rectangle'),
            dict(slot=2,chart=dict(kind='COLUMN_CLUSTERED',categories=['blue','red'],
                                   series={'Trial A':[4,7]},unit='ms'))])]
    plan=dict(case_id='demo',template=str(base),changes=['synthetic build'],audience='lab',
              count=2,budget_s=30,pages=pages)
    path=d/'demo.json'
    write(path,plan)
    return path

def check(d):
    probe=Presentation()
    sheet=probe.slides.add_slide(probe.slide_layouts[6])
    narrow=sheet.shapes.add_textbox(Pt(72),Pt(72),Pt(86),Pt(21.6))
    narrow.text_frame.text='This deliberately long sentence cannot fit in the tiny box without overflowing the frame.'
    other=sheet.shapes.add_textbox(Pt(100),Pt(80),Pt(144),Pt(72))
    other.text_frame.text='overlap'
    alerts=geometry(sheet,probe)
    assert any(len(a)>2 and a[1]=='text overflow risk' for a in alerts),alerts
    assert any(len(a)>3 and a[2]=='check overlap' for a in alerts),alerts
    print('PASS geometry reports overlapping shapes and estimated text overflow')
    path=fixture(d)
    out=d/'run'
    meta=build(path,out)
    info=read(out/'pages.json')
    assert not meta['flags'] and info[0]['sources'][0]['quote_check']=='matched'
    p=Presentation(out/'talk.pptx')
    assert p.slides[0].shapes.title.text=='One observed run'
    assert p.slides[0].placeholders[1].table.cell(1,1).text=='4'
    assert 'repeatability' in notes(p.slides[0])
    assert p.slides[1].placeholders[2].chart.series[0].values[1]==7
    assert info[1]['master']==info[0]['master']
    from stage import stage
    case=d/'case.json'
    write(case,dict(case_id='demo',output_contract=dict(type='object',additionalProperties=False,
         required=['case_id','slides','slide_count'],properties=dict(case_id={'type':'string'},
         slides={'type':'array'},slide_count={'type':'integer'}))))
    staged=stage(case,out,d/'closed')
    assert set(staged)=={'case_id','slides','slide_count'} and staged['slide_count']==2
    assert all(pg['template']['theme_palette_and_fonts_match'] and pg['source_refs'] for pg in staged['slides'])
    assert staged['slides'][1]['talk']['end_s']==25 and staged['slides'][1]['talk']['start_s']==15
    assert read(d/'closed/audit.json')['draft_review']['status']=='partial'
    print('PASS: closed schema, full deck theme, timing and source map')
    values={r['literal']:r for r in info[0]['number_review']}
    assert values['4']['state']=='quote_token' and values['7']['state']=='unlinked'
    from claim_check import inspect_page
    probe=dict(claim="52.25% or 55.25%, not 5225%",notes="",shapes=[],
               sources=[dict(file="erratum",loc="p1",quote="52.25% replaces 55.25%.",quote_check="matched")])
    assert [r["state"] for r in inspect_page(probe)]==['check_context','check_context','unlinked']
    from stage import stage
    case=d/'case.json'
    write(case,dict(case_id='demo',output_contract=dict(required=['speaker_notes','slide_count'])))
    handoff=d/'handoff'
    result=stage(case,out,handoff)
    assert result['slide_count']==2 and len(result['speaker_notes'])==2
    delivered=read(handoff/'plan.json')
    img=delivered['pages'][1]['blocks'][0]['image']
    assert Path(img).name==img and digest(handoff/img)==digest(d/'sample.png')
    assert read(handoff/'audit.json')['evidence_sha256']['plan.json']==digest(handoff/'plan.json')
    orig=(d/'excerpt.txt').read_bytes()
    (d/'excerpt.txt').write_bytes(b'Changed source')
    try:
        stage(case,out,d/'stale')
    except ValueError as exc:
        assert 'changed source' in str(exc)
    else:
        raise AssertionError('Source changed after build')
    (d/'excerpt.txt').write_bytes(orig)
    print('PASS quote location, number context, packaged image and stale-source refusal')
    from pdf_api import fitz
    pdf=fitz.open()
    pg=pdf.new_page()
    pg.insert_text((60,70),'Figure 1. Example')
    pdf.save(d/'paper.pdf')
    pdf.close()
    paper(d/'paper.pdf',d/'index.json')
    crop(d/'paper.pdf',1,[30,30,200,100],d/'cut.png')
    assert read(d/'index.json')[0]['captions']
    src=dict(file=str(d/'paper.pdf'),page=1,loc='Fig 1',supports='demo label')
    assert sources(dict(sources=[dict(src,quote='Figure 9')]),[])[0]['quote_check']=='check_quote'
    for change in (dict(page=99),dict(page=0),dict(rect=[-1,0,70,25])):
        try: sources(dict(sources=[dict(src,**change)]),[])
        except ValueError: pass
        else: raise AssertionError('Bad source location accepted')
    assert sources(dict(sources=[src]),[])[0]['location_check']=='page_in_bounds'
    print('PASS: editable table/chart, notes, layout, PDF caption, crop, quote and location checks')
    if meta['preview']['state'] not in ('exported','unavailable'):
        raise RuntimeError(meta['preview'])
if __name__=='__main__':
    if len(sys.argv)>1:
        d=Path(sys.argv[1])
        d.mkdir(parents=True,exist_ok=False)
        check(d.resolve())
    else:
        with tempfile.TemporaryDirectory() as t:
            check(Path(t))
