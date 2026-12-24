"""Check use-site paint against a standalone vector, including conflicting host CSS."""
from series import ET,asset_svg,css_props,tag
import io
import cairosvg
from PIL import Image
from pathlib import Path
import tempfile
from series import save,build,glossary

asset=b'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
    width="30" height="10" viewBox="0 0 30 10">
    <defs><g id="unit"><rect width="10" height="10"/>
    <rect x="4" y="4" width="2" height="2" fill="#00aa77"/></g></defs>
    <use xlink:href="#unit" fill="#cc3333"/>
    <g fill="#3366ff"><use xlink:href="#unit" x="10"/></g>
    <use xlink:href="#unit" x="20"/></svg>'''


def raster(b):
    return Image.open(io.BytesIO(cairosvg.svg2png(bytestring=b,output_width=120))).convert("RGBA")


def run():
    gold=raster(asset)
    assert [gold.getpixel((x,5))[:3] for x in (5,45,85)]==[(204,51,51),(51,102,255),(0,0,0)]
    for rule in ['.other{fill:green}', 'rect, use, g {fill:purple !important;stroke:red;stroke-width:2}',
                 'svg {fill:orange} g {fill-opacity:.2} rect {opacity:.4}']:
        page=ET.Element(tag("svg"),width="30",height="10")
        ET.SubElement(page,tag('style')).text=rule
        page.append(asset_svg(asset,'slot2-',css_props(page)))
        image=raster(ET.tostring(page))
        assert image.size==gold.size and image.tobytes()==gold.tobytes(),rule
    print("PASS three host CSS fixtures, per-instance fill, nested inheritance, explicit paint and default black")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        src='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 150"><text id="line" x="5" y="30">Fe<tspan fill="red">ed</tspan> and Feed solution, Feedback, Feed rate</text><text id="rest" y="80">T = 20 °C</text></svg>'
        (root/'a.svg').write_text(src,encoding='utf8')
        (root/'terms.csv').write_text('old,new\nFeed,Feed solution\nFeed rate,Flow\n',encoding='utf8')
        save(root/'kit.json',dict(version='test',assets={},mapping={},styles={}))
        figure=dict(source='a.svg',name='first',roles={},instances={},expected={})
        plan=dict(kit='kit.json',figures=[figure],terms_csv='terms.csv')
        save(root/'plan.json',plan)
        a=build(root/'plan.json',root/'one')[0]
        assert a['labels']==['Feed solution and Feed solution, Feedback, Flow','T = 20 °C']
        assert ET.parse(root/'one/first.svg').find('.//'+tag('tspan')).get('fill')=='red'
        figure.update(source='one/first.svg',name='second')
        save(root/'plan.json',plan)
        b=build(root/'plan.json',root/'two')[0]
        assert b['labels']==a['labels'] and not b['terms']
        (root/'terms.csv').write_text('old,new\nA,B\nB,C\n',encoding='utf8')
        try:glossary(root/'terms.csv')
        except ValueError:pass
        else:raise AssertionError('Chained replacement accepted')
        print('PASS split spans, protected target phrases, word boundaries, repeated pass and conflict')

if __name__=='__main__':run()
