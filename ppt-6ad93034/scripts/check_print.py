"""Exercise rotated PDF sources, nested text and contrast on both light and dark backgrounds."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B check_print.py')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
from deck import crop, paper, read, sources, inspect_export, Presentation, Pt
import tempfile
from pathlib import Path
from pdf_api import fitz
from PIL import Image


def check(d):
    src=d/'source.pdf'
    with fitz.open() as doc:
        for rotation in (0,90,180,270):
            pg=doc.new_page(width=420,height=260)
            pg.set_cropbox(fitz.Rect(20,50,370,200))
            pg.draw_rect(fitz.Rect(203,41,297,94),color=None,fill=(1,0,0))
            pg.insert_text((214,70),'Figure 4')
            pg.set_rotation(rotation)
        doc.save(src)
    paper(src,d/'map.json')
    rect=[200,40,300,95]
    for item in read(d/'map.json'):
        i=item['page']
        assert item['rect']==[0,0,350,150]
        dest=d/('plot%d.png'%i)
        crop(src,i,rect,dest)
        with Image.open(dest) as im:
            assert im.size==((165,300) if item['rotation']%180 else (300,165))
            assert sum(1 for p in im.convert('RGB').getdata() if p[0]>240 and p[1]<20)>.7*im.width*im.height
        issues=[]
        got=sources(dict(sources=[dict(file=str(src),page=i,rect=rect,loc='panel',quote='Figure 4',supports='label')]),issues)
        assert got[0]['quote_check']=='matched' and not issues
    try:crop(src,2,[100,200,140,280],d/'no.png')
    except ValueError:pass
    else:raise AssertionError('Visual rectangle passed as unrotated')
    p=Presentation()
    sl=p.slides.add_slide(p.slide_layouts[6])
    g=sl.shapes.add_group_shape()
    box=g.shapes.add_textbox(Pt(25),Pt(21),Pt(200),Pt(25))
    box.text='Absent inside group'
    path=d/'review.pdf'
    with fitz.open() as doc:
        pg=doc.new_page(width=330,height=195)
        pg.draw_rect(fitz.Rect(0,90,330,195),fill=(0,0,0),color=None)
        for y,t,v in [(34,'Black on white',0),(65,'Gray on white',.83),(123,'White on black',1),(162,'Gray on black',.2)]:
            pg.insert_text((24,y),t,color=(v,v,v),fontsize=16)
        doc.save(path)
    result=inspect_export(path,d,p,'local synthetic PDF')['pages'][0]
    assert result['missing_text_candidates']==[[box.shape_id,box.text]]
    assert [v['text'] for v in result['legibility']['low_contrast']]==['Gray on white','Gray on black']
    assert result['legibility']['checked']==4
    from deck import footers, qn
    page=p.slides.add_slide(p.slide_layouts[1])
    footers(page,dict(footer='Lab',number=True,ink='#595959',ink_reason='Approved test contrast'),2,[])
    template=d/'fields.pptx'
    p.save(template)
    page=Presentation(template).slides[1]
    fields=list(page._element.iter(qn('a:fld')))
    assert any(n.get('type')=='slidenum' and n.find(qn('a:t')).text=='2' for n in fields)
    colored=[s for s in page.shapes if any(n.get('val')=='595959' for n in s._element.iter(qn('a:srgbClr')))]
    assert len(colored)==2 and any(s.text=='Lab' for s in colored)
    print('PASS scoped footer color and native slide number field')
    print('PASS rotated crops and quotations, bad crop rejected, group label, light and dark contrast')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:check(Path(tmp))
