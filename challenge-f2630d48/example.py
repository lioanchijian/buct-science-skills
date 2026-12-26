"""Self-contained synthetic fixture. Supply a CJK-capable font plus optional fallbacks."""
from labels import *
import sys

def example(root,fonts):
    root=Path(root)
    root.mkdir()
    p={'source':'before.png','size':[780,180],'px':27,'min_px':19,'fonts':[str(Path(f).resolve()) for f in fonts],
       'background':'white','protect':[[350,82,80,20]],'versions':{'dual':['zh','en'],'english':['en']},
       'labels':[
        {'id':'a','old':'TEMP','text':{'zh':'培养温度','en':'Incubation temperature'},'box':[25,26,310,128],'erase':[60,60,225,58]},
        {'id':'b','old':'OD','text':{'zh':'光密度（600 nm）','en':'Optical density (600 nm)'},'box':[445,26,310,128],'erase':[460,60,225,58]},
        {'id':'del','old':'obsolete','delete':True,'erase':[348,35,83,25],'box':[348,35,83,25]}]}
    bmp=Image.new('RGB',tuple(p['size']),'white')
    d=ImageDraw.Draw(bmp)
    for off in [15,435]:
        d.rounded_rectangle((off,15,off+330,165),radius=12,outline='#127591',width=3)
    d.line((350,92,426,92),fill='#127591',width=3)
    d.polygon([(426,92),(416,87),(416,97)],fill='#127591')
    font=ImageFont.truetype(p['fonts'][0],18)
    for m in p['labels']:
        x,y=m['erase'][:2]
        d.text((x,y),m['old'],font=font,fill='black')
    bmp.save(root/'before.png')
    def save():
        (root/'plan.json').write_text(json.dumps(p,indent=2,ensure_ascii=False),encoding='utf8')
    p['review_crops']=True
    save()
    result=run(root/'plan.json',root/'png')
    for row in result['versions']['dual']['labels']:
        assert row['review']['changed_pixels'] and (root/'png'/row['review']['file']).is_file()
    Image.new('RGB',bmp.size,'white').save(root/'clean.png')
    mask=Image.new('L',bmp.size)
    for item in p['labels']:mask.paste(255,box(item['erase'],*bmp.size))
    mask.save(root/'mask.png')
    (root/'plate.json').write_text(json.dumps(dict(p,clean='clean.png',mask='mask.png',feather_px=2)),encoding='utf8')
    feather=run(root/'plate.json',root/'feather')
    assert feather['versions']['dual']['outside_changed_pixels']==0
    assert result['versions']['dual']['outside_changed_pixels']==0
    assert all(l['deleted'] or l['drawn']==l['expected'] for l in result['versions']['dual']['labels'])
    # A CJK font may fit the entire English phrase on one line.
    # Test actual extents first, then force a wrap using measured advances.
    label=result['versions']['dual']['labels'][0]
    rows=label['lines']
    assert [ln['language'] for ln in rows] in (['zh','en'],['zh','en','en'])
    assert all(28<=ln['ink'][0]<ln['ink'][2]<=332 and 29<=ln['ink'][1]<ln['ink'][3]<=151 for ln in rows)
    fs=FontSet(p['fonts'])
    phrase=label['expected']['en']
    def width(text):
        bounds,_=fs.measure(text,label['size'])
        return math.ceil(bounds[2]-bounds[0])
    narrow=max(width('Incubation '),width('temperature'))
    assert narrow<width(phrase)
    assert len(rows)==(2 if width(phrase)<=304 else 3)
    for limit,expected in [(narrow,2),(width(phrase)+1,1)]:
        wrapped=fs.lines(phrase,label['size'],limit)
        assert len(wrapped)==expected and all(b[2]-b[0]<=limit for b,_,_ in wrapped)
        assert ''.join(t for _,runs,_ in wrapped for _,t,_ in runs)==phrase
    p['labels'][0]['text']['en']='Part A\nPart B'
    save()
    manual=run(root/'plan.json',root/'manual')
    assert manual['versions']['english']['labels'][0]['drawn']['en']=='Part A\nPart B'
    scientific='Dose 5.0 × 10⁻³ mol/L'
    assert list(splitpoints(scientific))==[5,len(scientific)]
    sentence='As shown in Figure 2 shows values 12 mg and 3 runs at 20 °C.'
    cuts=[0]+list(splitpoints(sentence))
    segments=[sentence[a:b] for a,b in zip(cuts,cuts[1:])]
    assert '2 ' in [x[-2:] for x in segments] and any(x.startswith('shows') for x in segments), segments
    assert any(x.strip()=='12 mg' for x in segments) and any(x.startswith('3 ') for x in segments), segments
    good=ET.fromstring(f'<svg xmlns="{NS}"><rect fill="url( #grad )"/></svg>')
    static_source(good)
    bad=ET.fromstring(f'<svg xmlns="{NS}"><rect fill="url(http://example.invalid/x#c)"/></svg>')
    try: static_source(bad)
    except ValueError as e: assert 'local references' in str(e)
    else: raise AssertionError('external paint server accepted')
    old_box=p['labels'][2]['erase']
    p['labels'][2]['erase']=p['labels'][0]['erase']
    save()
    try: run(root/'plan.json',root/'bad-mask')
    except ValueError as e: assert 'overlapping erase' in str(e)
    else: raise AssertionError('overlapping erasures')
    p['labels'][2]['erase']=old_box
    p['labels'][0]['text']['en']='Incubation temperature'
    print('PASS hard breaks, scientific number, unit-aware wrapping, local URL spacing, overlapping erasure rejection')
    p['source']='before.svg'
    (root/'before.svg').write_text(f'<svg xmlns="{NS}" viewBox="0 0 780 180"><path d="M350 92 H426" stroke="black"/><text id="a">TEMP</text><text id="b">OD</text><text id="del">obsolete</text></svg>',encoding='utf8')
    save()
    checked=run(root/'plan.json',root/'svg')
    if checked["versions"]["dual"]["visibility"]["status"]=="rendered":
        original=(root/'before.svg').read_text(encoding="utf8")
        (root/'before.svg').write_text(original.replace('<path','<rect width="780" height="180" fill="#173447"/><path'),encoding='utf8')
        try: run(root/'plan.json',root/'invisible')
        except ValueError as exc: assert "invisible SVG text line" in str(exc)
        else: raise AssertionError('invisible SVG label accepted')
        (root/'before.svg').write_text(original,encoding="utf8")
        print("PASS rendered text and same-color rejection")
    (root/'nested.svg').write_text(f'<svg xmlns="{NS}" viewBox="0 0 780 180"><g id="layer1"><text id="a">TEMP</text><text id="b">OD</text><text id="del">obsolete</text></g></svg>',encoding='utf8')
    p['source']='nested.svg'
    save()
    nested=run(root/'plan.json',root/'svgnested')
    assert nested['versions']['dual']['labels'][0]['lines']
    edited=ET.parse(root/'svgnested/dual.svg').getroot()
    assert edited.find('.//*[@id="layer1"]/*[@id="a"]') is not None
    (root/'nested.svg').write_text(f'<svg xmlns="{NS}" viewBox="0 0 780 180"><g id="layer1" transform="translate(4,0)"><text id="a">TEMP</text><text id="b">OD</text><text id="del">obsolete</text></g></svg>',encoding='utf8')
    shifted=run(root/'plan.json',root/'shifted')
    assert shifted['versions']['dual']['labels'][0]['original_to_canvas'][4]==4
    s=(root/'nested.svg').read_text('utf8')
    (root/'nested.svg').write_text(s.replace('0 0 780 180','15 -21 390 90').replace('translate(4,0)','translate(8,3) scale(0.5)'),encoding='utf8')
    moved=run(root/'plan.json',root/'rescaled')
    assert moved['versions']['english']['labels'][0]['original_to_canvas']==(1,0,0,1,-14,48)
    (root/'nested.svg').write_text(s.replace('viewBox="0 0 780 180"','width="780px" height="180"').replace('translate(4,0)','rotate(90)'),encoding='utf8')
    try:run(root/'plan.json',root/'rotated')
    except ValueError as exc:assert 'horizontal' in str(exc)
    else:raise AssertionError('Implicit text rotation')
    for item in p['labels']:item['horizontal']=True
    save()
    run(root/'plan.json',root/'authorized')
    print('PASS nested transforms, nonzero viewBox, rotation guard, pixel dimensions, masked compositing and visual proofs')
    p['protect'].append([0,0,340,178])
    try: solve(p,FontSet(p['fonts']),['en'])
    except ValueError as e: assert 'cannot fit' in str(e)
    else: raise AssertionError('missed overlap')
    print('PNG + SVG, 2 languages, 2 versions, deletion, protected collision rejected')
if __name__=='__main__': example(sys.argv[1],sys.argv[2:])
