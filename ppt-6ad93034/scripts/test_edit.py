"""Synthetic revision and rollback guard tests."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B test_edit.py [NEW_FOLDER]')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
from demo import fixture
from edit import *

def smoke(d):
    planfile=fixture(d)
    build(planfile,d/'v1',True)
    base=d/'v1/talk.pptx'
    p=Presentation(base)
    plan=read(planfile)
    for i,page in enumerate(plan['pages'],1):
        page['page']=i
        del page['notes']
    plan.update(start=str(base),sha256=digest(base),changes=['Localize group label'])
    sl=p.slides[0]
    plan['pages'][0]['ops']=[
        dict(op='cell',id=sl.placeholders[1].shape_id,cell=[1,0],before='blue',after='Blue',why='Title case'),
        dict(op='text',id=sl.shapes.title.shape_id,before='One observed run',
             after='One observed trial',why='Match legend')]
    write(d/'edit.json',plan)
    meta=revise(d/'edit.json',d/'v2',True)
    assert meta['touched_pages']==[1] and not meta['flags']
    assert not read(d/'v2/diff.json')[1]['changed']
    assert Presentation(d/'v2/talk.pptx').slides[0].placeholders[1].table.cell(1,0).text=='Blue'
    assert digest(base)==plan['sha256']
    native=sl.placeholders[1]
    cell=native.table.cell(1,1)
    for value,piece in [('40.2','4'),('-4.0','4.0'),('1.4e-3','1.4'),('1,400','400')]:
        cell.text=value
        op=dict(op='cell',id=native.shape_id,cell=[1,1],before=piece,after='7',why='test')
        try: patch_slide(sl,op)
        except ValueError: pass
        else: raise AssertionError('Accepted part of a number')
        assert cell.text==value
        patch_slide(sl,dict(op,before=value,after='4'))
        assert cell.text=='4'
    print('PASS: numeric edits require the full measurement')
    sl=p.slides[1]
    chart=sl.placeholders[2]
    chart.chart.replace_data(data_for(dict(categories=['15','50'],series={'Trial A':[.425,.5525]},
                                            formats={'Trial A':'0.00%'})))
    chart.chart.value_axis.tick_labels.number_format='0.00%'
    p.save(d/'percent.pptx')
    patch_slide(sl,dict(id=chart.shape_id,op='chart',before=view(chart),why='Correct category only',
             after=dict(categories=['10','50'],series={'Trial A':[.425,.5525]})))
    p.save(d/'changed.pptx')
    assert compare(d/'percent.pptx',d/'changed.pptx')[1]['changed']
    after=view(Presentation(d/'changed.pptx').slides[1].placeholders[2])
    assert after['categories']==['10','50'] and after['series'][0]['number_format']=='0.00%'
    print('PASS category-only revision detected and percentage format retained')
    patch_slide(sl,dict(id=chart.shape_id,op='chart',before=view(chart),why='Labels',
             after=dict(categories=['Blue','Red'],series={'Trial A':[4,7]},formats={'Trial A':'General'})))
    pic=sl.placeholders[1]
    patch_slide(sl,dict(id=pic.shape_id,op='picture',before=view(pic)['sha256'],why='Fit',
                        after=str(d/'sample.png')))
    try:
        patch_slide(sl,dict(op='text',id=sl.shapes.title.shape_id,before='incorrect',after='X',why='test'))
    except ValueError:
        print('PASS: guarded text/cell edit, chart & picture operations, no drift on untouched slide, wrong edit refused')
    else:
        raise AssertionError('Bad edit accepted')

if __name__=='__main__':
    if len(sys.argv)>1:
        d=Path(sys.argv[1])
        d.mkdir(parents=True,exist_ok=False)
        smoke(d.resolve())
    else:
        with tempfile.TemporaryDirectory() as t:
            smoke(Path(t))
