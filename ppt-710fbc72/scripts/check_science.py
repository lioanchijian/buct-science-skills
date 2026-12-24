"""Exercise real template changes, then read the saved shapes and chart point independently."""
from demo import fixture
from migrate import *
from pptx.dml.color import RGBColor


def sample(d):
    initial=fixture(d)
    build(initial,d/'raw',True)
    p=Presentation(d/'raw/talk.pptx')
    def symbol(tf,prefix,digit,baseline,suffix):
        tf.clear()
        para=tf.paragraphs[0]
        for txt,shift in ((prefix,0),(digit,baseline),(suffix,0)):
            run=para.add_run()
            run.text=txt
            if shift:run._r.get_or_add_rPr().set('baseline',str(shift))
            else:run.font.italic=True
    symbol(p.slides[0].shapes.title.text_frame,'CO','2',-25000,' signal')
    symbol(p.slides[0].placeholders[2].text_frame,'Area in m','2',30000,' per plot')
    symbol(p.slides[0].placeholders[1].table.cell(0,1).text_frame,'H','2',-25000,'O')
    chart=p.slides[1].placeholders[2].chart
    image=p.slides[1].placeholders[1]
    image.crop_left=.2
    image.crop_right=.1
    image.crop_top=.25
    paint=chart.series[0].points[1].format.fill
    paint.solid()
    paint.fore_color.rgb=RGBColor.from_string("AC3C21")
    source=d/'original.pptx'
    p.save(source)
    template=Presentation()
    template.slide_width=Pt(960)
    template.slide_height=Pt(540)
    target=d/'target.pptx'
    template.save(target)
    case=d/'case.json'
    write(case,dict(case_id=read(initial)['case_id'],output_contract=dict(layouts=[3,dict(page=2,layout_index=3)])))
    suggest(source,target,d/'index.json',case)
    plan=read(initial)
    plan.update(start=str(source),template=str(target),start_sha256=digest(source),target_sha256=digest(target))
    for i,(page,old) in enumerate(zip(plan['pages'],read(d/'index.json')['source']),1):
        page.pop('title')
        page.pop('layout')
        assert [o['layout'] for o in old['candidates']]==[3]
        page.update(old_pages=[i],title_from=old['title_from'],blocks=[
            dict(slot=s['idx'],caption='Synthetic test image',**{'from':s['ref']})
            for s in old['objects'] if s['ref']!=old['title_from']])
    write(d/'plan.json',plan)
    migrate(d/'plan.json',d/'moved',True,case=case)
    moved=Presentation(d/'moved/talk.pptx')
    sl=moved.slides[0]
    for tf,value,shift in [(sl.shapes.title.text_frame,'CO2 signal','-25000'),
                           (sl.placeholders[2].text_frame,'Area in m2 per plot','30000'),
                           (sl.placeholders[1].table.cell(0,1).text_frame,'H2O','-25000')]:
        assert tf.text==value
        r=tf.paragraphs[0].runs
        assert r[0].font.italic and r[1].text=='2' and r[1]._r.rPr.get('baseline')==shift
    assert read(d/'moved/pages.json')[0]['notation_verified']==3
    assert moved.slides[1].placeholders[1].image.size==(140,60)
    assert read(d/'moved/plan.json')['pages'][1]['blocks'][0]['visible_crop']['rect_px']==[40,20,180,80]
    write(d/'conflicting.json',dict(plan,layouts=[1,3]))
    try:migrate(d/'conflicting.json',d/'rejected',True,case=case)
    except ValueError as e:assert 'conflicting layout' in str(e)
    else:raise AssertionError('Silently changed required layout')
    c=moved.slides[1].placeholders[2].chart
    assert list(c.series[0].values)==[4,7]
    assert str(c.series[0].points[1].format.fill.fore_color.rgb)=='AC3C21'
    colors=describe_chart(c)['point_colors']
    assert colors==[dict(index=1,category='red',series='Trial A',rgb='AC3C21')]
    c.series[0].points[1].format.fill.fore_color.rgb=RGBColor.from_string('000000')
    try:compare_native(dict(point_colors=colors),describe_chart(c))
    except ValueError as e:assert 'point colors' in str(e)
    else:raise AssertionError('Repaint passed')
    c.series[0].points[1].format.line.width=Pt(2)
    try:native_chart(moved.slides[1].placeholders[2])
    except ValueError as e:assert 'point formatting' in str(e)
    else:raise AssertionError('Complex point style silently discarded')
    print('PASS title, body, table notation, chart category and RGB readback and two negatives')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as work:sample(Path(work))
