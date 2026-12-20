"""A reproducible two-panel fixture, incremental update and negative control."""
from series import *
import sys

def demo(out,png=True):
    out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=False)
    def write(fn,s): (out/fn).write_text(s,encoding='utf-8')
    def shape(i):
        common='<defs><linearGradient id="g"><stop stop-color="#b2e1ee"/><stop offset="1" stop-color="#5cb3c5"/></linearGradient></defs>'
        outer='<circle cx="32" cy="32" r="29" fill="url(#g)" stroke="#135368" stroke-width="2"/>'
        core='<circle cx="32" cy="32" r="9" fill="#e47a50"/>' if i else ''
        return f'<svg xmlns="{NS}" viewBox="0 0 64 64">{common}{outer}{core}</svg>'
    for i,n in enumerate(['empty','loaded']): write(n+'.svg',shape(i))
    kit={'version':'1.0','assets':{'A':{'file':'empty.svg','meaning':'empty capsule'},'B':{'file':'loaded.svg','meaning':'loaded capsule'}},
         'mapping':{'before':'A','after':'B'},'styles':{'body':{'font-size':15,'font-family':'DejaVu Sans, Arial, sans-serif','fill':'#18354A'},
         'flow':{'stroke':'#365c72','stroke-width':2.5,'stroke-linecap':'round'}}}
    save(out/'style.json',kit)
    plan={'kit':'style.json','figures':[]}
    for j in range(2):
        w,h,x,y,arrow=(300,136,196,14,'M126 47 H170') if not j else (140,262,38,144,'M70 116 V132')
        s=f'''<svg xmlns="{NS}" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
        <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10Z" fill="#365c72"/></marker></defs>
        <rect width="100%" height="100%" fill="white"/>
        <g id="s1"><circle r="10"/></g><g id="s2"/>
        <path id="edge" d="{arrow}" stroke="black" marker-end="url(#arrow)"/>
        <text id="t1" text-anchor="middle" x="70" y="102">Empty</text>
        <text id="t2" text-anchor="middle" x="{x+32}" y="{y+88}">Loaded</text></svg>'''
        src='src%d.svg'%j
        write(src,s)
        plan['figures'].append({'name':'panel%d'%j,'source':src,'labels':['Empty','Loaded'],
           'instances':{'s1':{'stage':'before','box':[38,14,64,64]},'s2':{'stage':'after','box':[x,y,64,64]}},
           'expected':{'s1':'A','s2':'B'},'roles':{'edge':'flow','t1':'body','t2':'body'},'png_width':w*3 if png else 0})
    save(out/'plan.json',plan)
    results=build(out/'plan.json',out/'first')
    assert len(results)==2 and results[0]['instances'][0]['sha256']==results[1]['instances'][0]['sha256']
    plan['kit']='first/kit.json'
    plan['figures']=plan['figures'][1:]
    save(out/'again.json',plan)
    repeated=build(out/'again.json',out/'again')
    assert results[1]==repeated[0]
    plan['figures'][0]['instances']['s1']['stage']='after'
    save(out/'wrong.json',plan)
    try: build(out/'wrong.json',out/'wrong')
    except ValueError as e: assert 'stage/asset mismatch' in str(e)
    else: raise AssertionError('swapped asset accepted')
    # A normal icon with implicit black paint must not inherit an empty fill.
    asset=f'<svg xmlns="{NS}" viewBox="0 0 30 30"><defs><clipPath id="c"><circle r="14" cx="15" cy="15"/></clipPath></defs><rect width="30" height="30" clip-path="url( #c )"/></svg>'
    write('plain.svg',asset)
    kit['assets']['A']['file']='plain.svg'
    save(out/'plain.json',kit)
    fig=plan['figures'][0]
    fig['instances']['s1']['stage']='before'
    plan['kit']='plain.json'
    original=(out/fig['source']).read_text(encoding='utf-8')
    write(fig['source'],original.replace('id="s1"','id="s1" fill="none" stroke="red"'))
    save(out/'isolate.json',plan)
    build(out/'isolate.json',out/'isolate')
    mounted=ET.parse(out/'isolate/panel1.svg').find('.//*[@id="s1"]')[0]
    assert mounted.get('fill')=='#000000' and mounted.get('stroke')=='none'
    if png:
        from PIL import Image
        with Image.open(out/'isolate/panel1.png') as img:
            assert img.convert('RGB').getpixel((210,138))==(0,0,0)
    write(fig['source'],original.replace('id="s1"','id="s1" opacity=".4"'))
    try: build(out/'isolate.json',out/'dim')
    except ValueError as e: assert 'opacity' in str(e)
    else: raise AssertionError('old opacity damaged the icon')
    write(fig['source'],original.replace('id="s1"','id="s1" transform="translate(200 0) scale(1.5)"'))
    try: build(out/'isolate.json',out/'outside')
    except ValueError as e: assert 'outside canvas' in str(e)
    else: raise AssertionError('off-canvas placement accepted')
    assert transformed([(1,2)],'translate(5,10) scale(3)')==[(8,16)]
    styled=original.replace('<defs>','<style>#s1 * { fill: #ff0000; stroke: #00ff00; }</style><defs>')
    write(fig['source'],styled)
    build(out/'isolate.json',out/'shield')
    frozen_slot=ET.parse(out/'shield/panel1.svg').find('.//*[@id="s1"]')[0]
    live=[e for e in frozen_slot.iter() if e.get('style') and e is not frozen_slot]
    assert live and all('!important' in e.get('style','') for e in live), 'stylesheet could repaint asset'
    assert all('fill:#000000 !important' in e.get('style','') for e in live)
    write(fig['source'],original)
    # A kit in a subfolder may point to an asset kept beside the plan folder.
    (out/'shared').mkdir()
    write('shared_asset.svg', f'<svg xmlns="{NS}" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>')
    shared=dict(kit); shared['assets']={'A':{'file':'shared_asset.svg'}}
    save(out/'shared'/'kit.json',shared)
    fb=dict(plan); fb['kit']='shared/kit.json'
    fb['figures']=[dict(fig,source='src1.svg',instances={'s1':{'stage':'before','box':[38,14,64,64]}},
                        expected={'s1':'A'},roles={})]
    save(out/'fallback.json',fb)
    built=build(out/'fallback.json',out/'fallback')
    assert built[0]['instances'][0]['asset']=='A' and (out/'fallback/assets/A.svg').is_file()
    # A closed path node can serve as a stage slot; its id and transform survive as a group.
    write('pathsrc.svg', f'<svg xmlns="{NS}" width="60" height="40" viewBox="0 0 60 40"><rect width="60" height="40" fill="white"/><path id="s1" transform="translate(10,10)" d="M0 0 h20 v20 h-20 z" fill="#ff0000"/></svg>')
    pkit=dict(kit); pkit['assets']={'A':{'file':'plain.svg'}}
    save(out/'pathkit.json',pkit)
    save(out/'pathplan.json',{'kit':'pathkit.json','figures':[{'name':'pathpanel','source':'pathsrc.svg',
        'expected':{'s1':'A'},'instances':{'s1':{'stage':'before','box':[0,0,20,20]}},'roles':{},'png_width':120}]})
    pb=build(out/'pathplan.json',out/'pathout')
    assert pb[0]['instances'][0]['canvas_bounds']==[10.0,10.0,30.0,30.0], pb[0]['instances'][0]['canvas_bounds']
    slot=ET.parse(out/'pathout/pathpanel.svg').find('.//*[@id="s1"]')
    assert slot.tag==tag('g') and slot.get('transform')=='translate(10,10)' and len(slot)==1
    print('PASS transform order and out-of-canvas rejection')
    print('PASS paint isolation, local clip reference, opacity rejection, stylesheet paint shield')
    print('PASS closed path slot converted to group with id and transform retained')
    print('2 figures, 4 placements, incremental SVG identical, swapped stage rejected, PNG:',png)
if __name__=='__main__': demo(sys.argv[1],'--svg-only' not in sys.argv)
