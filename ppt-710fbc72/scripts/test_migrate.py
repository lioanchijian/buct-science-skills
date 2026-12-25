"""Exercise the source-to-target slide lineage on two independent native files."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B test_migrate.py [NEW_FOLDER]')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
from migrate import *
from demo import fixture

def smoke(d):
    path=fixture(d)
    initial=read(path)
    initial['pages'][1]['blocks'][1]['chart'].update(
        title='Fig. 1, n = 6',x_title='Exposure (ms)',unit='Transmission (%)',
        categories=['10','50'],series={'Trial A':[.425,.5525]},formats={'Trial A':'0.00%'},tick_format='0.00%',
        gap_width=94,overlap=10,
        data_labels=dict(show_value=True,number_format='0.00%',number_format_is_linked=False,position='OUTSIDE_END'))
    write(path,initial)
    build(path,d/'v1',True)
    src=d/'v1/talk.pptx'
    t=Presentation()
    t.slide_width=Pt(960)
    t.slide_height=Pt(540)
    t.slide_layouts[3].name='Two-panel target'
    target=d/'target.pptx'
    t.save(target)
    idx=d/'scan.json'
    suggest(src,target,idx)
    inv=read(idx)
    plan=read(path)
    plan.update(start=str(src),start_sha256=inv['start_sha256'],template=str(target),
                target_sha256=inv['target_sha256'],changes=['test retarget'])
    for i,(pg,old) in enumerate(zip(plan['pages'],inv['source']),1):
        pg.update(old_pages=[i],title_from=old['title_from'],blocks=[],fields={'number':True,'footer':'Lab'})
        for obj in old['objects']:
            if obj['ref']!=pg['title_from']:
                pg['blocks'].append({'from':obj['ref'],'slot':obj['idx'],'caption':'Synthetic test only'})
    file=d/'retarget.json'
    write(file,plan)
    result=migrate(file,d/'v2',True)
    styles=read(d/'v2/styles.json')
    assert not styles['changed_parts']
    assert all(v['layout_matches'] for v in styles['pages'])
    assert not read(d/'v2/migration.json')['unmapped_objects']
    new=Presentation(d/'v2/talk.pptx')
    assert new.slides[0].slide_layout.name=='Two-panel target'
    assert new.slides[0].placeholders[1].table.cell(2,1).text=='7'
    chart=describe_chart(new.slides[1].placeholders[2].chart)
    assert chart['series'][0]['values']==[.425,.5525] and chart['series'][0]['number_format']=='0.00%'
    assert chart['title']=='Fig. 1, n = 6' and chart['x_title']=='Exposure (ms)' and chart['tick_format']=='0.00%'
    original=describe_chart(Presentation(src).slides[1].placeholders[2].chart)
    assert chart['legend_overlay_mode']==original['legend_overlay_mode']=='absent'
    assert chart['data_labels']==original['data_labels'] and chart['data_labels']['show_value']
    assert chart['data_labels']['number_format']=='0.00%' and not chart['data_labels']['number_format_is_linked']
    assert (chart['gap_width'],chart['overlap'])==(94,10)
    print('PASS retained sample size, axis unit, tick format and numeric series format')
    assert new.slide_width.pt==960
    assert new.slides[1].placeholders[11].text=='Lab'
    assert new.slides[1].placeholders[12].text=='2'
    print('PASS: adapted table and chart, target layout name and dimensions, all source objects mapped')
    # Independent copy. Keep the earlier unmerged case intact.
    merged=Presentation(src)
    t=merged.slides[0].placeholders[1].table
    t.cell(0,0).text='Group, time (ms)'
    t.cell(0,1).text=''
    t.cell(0,0).merge(t.cell(0,1))
    t.cell(1,0).text='Trial A'
    t.cell(2,0).text=''
    t.cell(1,0).merge(t.cell(2,0))
    t.columns[0].width,t.columns[1].width=Pt(180),Pt(112)
    merged.save(d/'span.pptx')
    write(d/'span.json',dict(plan,start=str(d/'span.pptx'),start_sha256=digest(d/'span.pptx')))
    migrate(d/'span.json',d/'span',True)
    recovered=Presentation(d/'span/talk.pptx').slides[0].placeholders[1].table
    assert grid_info(recovered)['merges']==[[0,0,0,1],[1,0,2,0]]
    assert [recovered.cell(i,1).text for i in (1,2)]==['4','7']
    assert abs(recovered.columns[0].width/recovered.columns[1].width-180/112)<1e-5
    for bad in ([[0,0,0,1],[0,1,1,1]], [[0,0,1,1]], [[-1,0,0,0]]):
        try: validate_grid([['Title',''],['','4']],bad)
        except ValueError: pass
        else: raise AssertionError('Invalid span accepted')
    print('PASS merged headers, values, column proportions and hidden-value protection')
    clean=read(d/'v2/styles.json')
    assert clean['integrity']['styles_unchanged'] and clean['integrity']['size_matches']
    assert clean['integrity']['slides']==2 and clean['integrity']['notes_present']==2
    assert not any(r.get('collisions') for r in clean['pages'])
    clash=read(file)
    blocks=clash['pages'][0]['blocks']
    textblock=next(b for b in blocks if 'from' in b and b.get('slot')==2)
    textblock['box']=[0,0,0.5,1]
    blocks.append(dict(textblock,box=[0.25,0,0.75,1]))
    write(d/'clash.json',clash)
    out=migrate(d/'clash.json',d/'clash',True)
    st=read(d/'clash/styles.json')
    assert any(r.get('collisions') for r in st['pages'])
    assert any('Overlapping' in f for f in out['flags'])
    print('PASS: clean adaptation keeps template styles and page size; overlapping placement is flagged')
    plan['pages'][0]['blocks'].pop()
    write(file,plan)
    assert any('Unmapped' in msg for msg in migrate(file,d/'negative',True)['flags'])
    print('PASS: missing source object detected')

if __name__=='__main__':
    if len(sys.argv)>1:
        d=Path(sys.argv[1])
        d.mkdir(parents=True,exist_ok=False)
        smoke(d.resolve())
    else:
        with tempfile.TemporaryDirectory() as t:
            smoke(Path(t))
