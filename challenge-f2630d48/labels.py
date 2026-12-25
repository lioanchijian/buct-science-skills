"""Exact label replacement in SVG viewport coordinates or native-resolution raster."""
from placement import placement,panels,viewport
import argparse, base64, copy, functools, hashlib, io, json, math, re, unicodedata
from pathlib import Path
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw, ImageFont, ImageChops

NS='http://www.w3.org/2000/svg'
ET.register_namespace('',NS)
ET.register_namespace('xlink','http://www.w3.org/1999/xlink')
def tag(s): return '{'+NS+'}'+s
def require(ok,msg):
    if not ok: raise ValueError(msg)
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def box(b,w,h):
    x,y,a,d=b
    require(0<=x<x+a<=w and 0<=y<y+d<=h, 'invalid box '+str(b))
    return x,y,x+a,y+d
def crosses(a,b):
    return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])
STOP_AFTER_NUMBER={'in','on','at','to','of','by','or','and','the','for','as','is','was','were',
    'are','with','from','that','this','than','not','a','an','be','can','may','per','vs','if','it'}
LOCAL_URL=re.compile(r'url\(\s*([\"\']?)#[^)]*\)',re.I)

def unit_follow(rest):
    """A space after a number is locked only when the next token looks like a unit symbol."""
    m=re.match(r'[^\s]+',rest)
    if not m: return False
    token=m.group(0).rstrip(',.;:)]}').strip()
    if not token or token.lower() in STOP_AFTER_NUMBER: return False
    if token[0] in '%‰°℃℉µμΩ': return True
    return bool(re.fullmatch(r'[a-zA-Z]{1,3}(?:[/·^][a-zA-Z]{1,3})?',token))

def splitpoints(t):
    left='（([【《“〈「'
    right='，。；：！？、）】》”〉」,.;:!?)]'
    # No break inside uncertainty, powers of ten or a comparison threshold.
    # Work with positions to preserve every code point, including the micro sign.
    number=r'[+−-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:[Ee][+−-]?\d+)?'
    unit=r'(?:\s*(?:[%‰°℃℉µμΩ][\wµμΩ°%℃℉·/⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹−^-]*|[a-zA-Z]{1,3}(?:[/·^][a-zA-Z]{1,3})?(?![a-zA-Z])))?'
    atomic=re.compile(r'(?:[<>≥≤≈=]\s*)?'+number+r'(?:\s*±\s*'+number+r')?(?:\s*[×·]\s*10(?:[⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+|\^[+−-]?\d+))?'+unit)
    locked={i for m in atomic.finditer(t) for i in range(m.start()+1,m.end())}
    for i in range(1,len(t)):
        if i in locked: continue
        a,b=t[i-1:i+1]
        if a in left or b in right or unicodedata.combining(b) or '\xa0' in (a,b): continue
        if a==' ':
            # Keep a number with its unit symbol, not with an arbitrary following word.
            locked_unit=bool(re.search(r'[\d⁰¹²³⁴⁵⁶⁷⁸⁹]\s+$',t[:i])) and unit_follow(t[i:])
            if not locked_unit: yield i
        elif not b.isspace() and any('\u3400'<=x<='\u9fff' for x in (a,b)): yield i
    yield len(t)
class FontSet:
    def __init__(self,paths):
        self.paths=paths
        self.cover=[]
        for p in paths:
            try:
                from fontTools.ttLib import TTFont
                f=TTFont(p,fontNumber=0,lazy=True)
                self.cover.append(set(f.getBestCmap()))
                f.close()
            except ImportError: self.cover.append(None)
        self.names=[self.font(i,16).getname()[0] for i in range(len(paths))]
        self.styles=[' '.join(self.font(i,16).getname()[1:]).lower() for i in range(len(paths))]
    @functools.lru_cache(None)
    def font(self,i,size): return ImageFont.truetype(str(self.paths[i]),size)
    @functools.lru_cache(None)
    def choose(self,c):
        for i,cp in enumerate(self.cover):
            if cp is not None:
                if ord(c) in cp: return i
            else:
                f=self.font(i,40)
                if bytes(f.getmask(c))!=bytes(f.getmask('\U0010ffff')): return i
        raise ValueError('no glyph for '+repr(c)+' U+%04X'%ord(c))
    def measure(self,t,size):
        runs=[]
        for c in t:
            i=self.choose(c)
            if runs and runs[-1][0]==i: runs[-1][1]+=c
            else: runs.append([i,c])
        x=0
        left=top=bottom=right=0
        result=[]
        for i,s in runs:
            f=self.font(i,size)
            a,b,c,d=f.getbbox(s,anchor='ls')
            left,top,bottom,right=min(left,x+a),min(top,b),max(bottom,d),max(right,x+c)
            result.append([i,s,x])
            x+=f.getlength(s)
        return (left,top,max(x,right),bottom),result
    def lines(self,text,size,width):
        require(isinstance(text,str) and text.strip() and '\r' not in text,'empty text or CR')
        lines=[]
        for paragraph,t in enumerate(text.split('\n')):
            require(bool(t.strip()),'blank line')
            cuts=[0]+list(splitpoints(t))
            best={0:(0,[])}
            for i,u in enumerate(cuts[:-1]):
                if u not in best: continue
                for v in cuts[i+1:]:
                    b,r=self.measure(t[u:v],size)
                    if b[2]-b[0]>width: break
                    score=best[u][0]+1+0.42*(1-(b[2]-b[0])/width)**2
                    if v not in best or score<best[v][0]: best[v]=score,best[u][1]+[(b,r)]
            if len(t) not in best: return None
            lines.extend((b,r,paragraph>0 and i==0) for i,(b,r) in enumerate(best[len(t)][1]))
        return lines

def fit(item,order,fs,size,pad):
    if item.get('delete') is True: return []
    x,y,w,h=item['box']
    rows=[]
    for lang in order:
        lines=fs.lines(item['text'][lang],size,w-2*pad)
        if not lines: return
        for b,r,hard in lines: rows.append((lang,b,r,hard))
    climb=max(-b[1] for _,b,_,_ in rows)
    drop=max(b[3] for _,b,_,_ in rows)
    step=max(math.ceil(size*1.22),climb+drop+2)
    height=step*(len(rows)-1)+climb+drop
    if height>h-2*pad: return
    by=y+int((h-height)/2)+climb
    out=[]
    for lang,b,r,hard in rows:
        f={'start':0,'middle':.5,'end':1}[item.get('align','middle')]
        bx=x+pad+f*(w-2*pad-b[2]+b[0])-b[0]
        ink=[math.floor(bx+b[0]),by+b[1],math.ceil(bx+b[2]),by+b[3]]
        out.append(dict(language=lang,hard_break=hard,ink=ink,runs=[[i,t,round(bx+dx,3),by] for i,t,dx in r]))
        by+=step
    return out

def solve(plan,fs,order):
    w,h=plan['size']
    forbidden=[box(b,w,h) for b in plan.get('protect',[])]
    minimum=plan['min_px']
    pad=plan.get('padding',3)
    require(minimum>0 and pad>=1 and order and len(order)==len(set(order)),'invalid size or order')
    layout={}
    groups={}
    for m in plan['labels']:
        require(m['id'] not in layout, 'duplicate label')
        layout[m['id']]=None
        box(m['box'],w,h)
        groups.setdefault(m.get('group','body'),[]).append(m)
    for g,items in groups.items():
        for size in range(plan.get('group_px',{}).get(g,plan['px']),minimum-1,-1):
            candidates=[fit(m,order,fs,size,pad) for m in items]
            if any(c is None for c in candidates): continue
            used=forbidden.copy()
            overlap=False
            for lines in candidates:
                for ln in lines:
                    a=ln['ink']
                    if any(crosses(a,b) for b in used): overlap=True
                    used.append(a)
            if not overlap:
                for m,lines in zip(items,candidates): layout[m['id']]=(size,lines)
                forbidden=used
                break
        else: raise ValueError('cannot fit group '+g+' at minimum; relocate approved boxes, check glyphs and protected regions')
    return layout

def structural(root,ids):
    root=copy.deepcopy(root)
    for p in root.iter():
        for e in list(p):
            if e.get('id') in ids: p.remove(e)
    return hashlib.sha256(ET.tostring(root)).hexdigest()

def clear(plan,base,src):
    w,h=plan['size']
    before=Image.open(src).convert('RGBA')
    require(before.size==(w,h),'raster dimensions')
    mask=Image.new('L',(w,h))
    rectangles=[]
    for m in plan['labels']:
        b=box(m['erase'],w,h)
        require(not any(crosses(b,old) for old in rectangles),'overlapping erase boxes; map each original label separately')
        rectangles.append(b)
        require(not any(crosses(b,box(z,w,h)) for z in plan.get('protect',[])),'erase crosses protected rectangle')
        mask.paste(255,b)
    if 'mask' in plan:
        actual=Image.open(base/plan['mask']).convert('L')
        require(actual.size==before.size and not ImageChops.subtract(actual,mask).getbbox(),'mask outside authorized regions')
        require(all(actual.crop(b).getbbox() for b in rectangles),'mask omits an entire label')
        mask=actual
    if 'clean' in plan:
        bg=Image.open(base/plan['clean']).convert('RGBA')
        require(bg.size==before.size,'clean plate size')
    else:
        bg=before.copy()
        for m in plan['labels']:
            color=m.get('background',plan.get('background'))
            require(color,'supply an explicit background or clean plate')
            bg.paste(Image.new('RGBA',tuple(m['erase'][2:]),color),tuple(m['erase'][:2]))
    radius=plan.get('feather_px',0)
    require(type(radius) is int and 0<=radius<=4,'feather_px must be an integer from 0 to 4')
    if radius:
        from PIL import ImageFilter,ImageOps
        require('clean' in plan and 'mask' in plan,'feathering needs a clean plate and approved mask')
        padded=ImageOps.expand(mask,border=radius,fill=0)
        soft=padded.filter(ImageFilter.GaussianBlur(radius/2)).crop((radius,radius,radius+w,radius+h))
        mask=ImageChops.darker(soft,mask)
    plate=Image.composite(bg,before,mask)
    for m,b in zip(plan['labels'],rectangles):
        if m.get('delete') and m.get('old'):
            require(any(band.getbbox() for band in ImageChops.difference(
                before.crop(b),plate.crop(b)).split()),'deletion did not change any pixels: '+m['id'])
    return before,plate,mask.point(lambda v:255 if v else 0)

def visible_svg(root,labels,w,h,original,review,protect):
    """Measure rendered ink against a copy with just the target labels removed."""
    try: import cairosvg
    except (ImportError,OSError):
        return {"status":"manual","reason":"CairoSVG unavailable"}
    scale=1. if review and max(w,h)<=2400 else min(2.,2400/max(w,h))
    dims=max(1,round(w*scale)),max(1,round(h*scale))
    def render(tree):
        raw=cairosvg.svg2png(bytestring=ET.tostring(tree),output_width=dims[0],output_height=dims[1])
        with Image.open(io.BytesIO(raw)) as im: return im.convert('RGBA')
    actual=render(root)
    parents={child:parent for parent in root.iter() for child in parent}
    elements={e.get("id"):e for e in root.iter() if e.get("id")}
    for label in labels:
        if label['deleted']: continue
        key=label["id"]
        node=elements[key]
        par=parents[node]
        at=list(par).index(node)
        par.remove(node)
        try: delta=ImageChops.difference(actual,render(root))
        finally: par.insert(at,node)
        channels=delta.split()
        changed=channels[0]
        for band in channels[1:]: changed=ImageChops.lighter(changed,band)
        for x,y,a,b in protect:
            require(not changed.crop((math.floor(x*dims[0]/w),math.floor(y*dims[1]/h),
                    math.ceil((x+a)*dims[0]/w),math.ceil((y+b)*dims[1]/h))).getbbox(),
                    'rendered ink overlaps protected area: '+key)
        bounds=changed.getbbox()
        if bounds:
            x,y,a,b=label['box']
            require(bounds[0]>=math.floor(x*dims[0]/w)-1 and bounds[1]>=math.floor(y*dims[1]/h)-1
                and bounds[2]<=math.ceil((x+a)*dims[0]/w)+1 and bounds[3]<=math.ceil((y+b)*dims[1]/h)+1,
                'rendered SVG text leaves the planned box: '+key)
        for line in label["lines"]:
            a,b,c,d=line["ink"]
            rect=math.floor(a*dims[0]/w),math.floor(b*dims[1]/h),math.ceil(c*dims[0]/w),math.ceil(d*dims[1]/h)
            n=sum(changed.crop(rect).histogram()[1:])
            require(n>0,'invisible SVG text line: '+key)
            line['visible_pixels']=n
    if review:panels(render(original),actual,labels,review,scale)
    return {"status":"rendered","renderer":"CairoSVG","size":list(dims)}


def static_source(root):
    for e in root.iter():
        require(e.tag not in {tag("script"),tag("foreignObject")},"static SVG required")
        for k,v in e.attrib.items():
            if k.split('}')[-1]=='href':
                require(v.startswith(('#','data:image/png;base64,','data:image/jpeg;base64,')),'inline SVG resources first')
        styles=[e.text or ""] if e.tag==tag('style') else []
        for text in styles+list(e.attrib.values()):
            rest=LOCAL_URL.sub('',text)
            require(not re.search(r'@import|url\s*\(',rest,re.I),
                    'use only local references in static SVG')

def run(planfile,folder):
    planfile=Path(planfile).resolve()
    base=planfile.parent
    p=load(planfile)
    fs=FontSet([base/f for f in p['fonts']])
    src=base/p['source']
    data=src.read_bytes()
    w,h=p['size']
    vector=src.suffix.lower()=='.svg'
    out=Path(folder)
    out.mkdir(parents=True,exist_ok=False)
    report={'source_sha256':hashlib.sha256(data).hexdigest(),'font_families':fs.names,
            'coverage_method':'cmap' if all(fs.cover) else 'missing glyph comparison','versions':{}}
    ids={m['id'] for m in p['labels']}
    require(ids and p['versions'],'empty plan')
    for stem,order in p['versions'].items():
        require(re.fullmatch(r'[\w.-]+',stem) and stem not in ['.','..'],'unsafe name')
        require(isinstance(order,list) and all(isinstance(k,str) and k for k in order),'language order must be a list')
        layout=solve(p,fs,order)
        result={'order':order,'labels':[]}
        review=out/('review-'+stem) if p.get('review_crops') is True else None
        report['versions'][stem]=result
        if vector:
            require(b"<!ENTITY" not in data.upper(),"inline text entities before editing")
            root=ET.fromstring(data)
            static_source(root)
            require(root.tag==tag('svg'),'need SVG root')
            viewport(root,w,h)
            require(not any(re.search(r'(?i)transform\s*:',node.text or '') for node in root.iter(tag('style'))),
                    'resolve stylesheet transforms first')
            original=copy.deepcopy(root)
            before=structural(root,ids)
            targets={}
            parents={child:parent for parent in root.iter() for child in parent}
            for el in root.iter():
                if el.get('id') not in ids: continue
                require(el.get('id') not in targets,'duplicate target id '+el.get('id'))
                require(el.tag==tag('text'),'target must be text')
                chain=parents.get(el)
                while chain is not None and chain is not root:
                    require(chain.tag==tag('g'),'target must sit in the root or plain g groups')
                    for key in ('mask','clip-path','filter'):
                        require(chain.get(key) in (None,'none'),'flatten ancestor '+key+' before editing '+el.get('id'))
                    chain=parents.get(chain)
                targets[el.get('id')]=el
        else:
            orig,img,changed=clear(p,base,src)
            draw=ImageDraw.Draw(img)
        for m in p['labels']:
            key=m['id']
            size,lines=layout[key]
            color=m.get('fill',p.get('fill','#173447'))
            if vector:
                require(key in targets,"missing target label "+key)
                el=targets[key]
                require(''.join(el.itertext())==m['old'],'wrong source label '+key)
                old_matrix,transform=placement(root,el,parents,w,h,m.get('horizontal') is True)
                tail=el.tail
                el.clear()
                el.tail=tail
                if transform:el.set('transform',transform)
                el.attrib.update({'id':key,'font-size':str(size),'fill':color,'text-anchor':'start','{http://www.w3.org/XML/1998/namespace}space':'preserve'})
            actual={lang:'' for lang in order}
            for line in lines:
                if line['hard_break']: actual[line['language']]+='\n'
                if not vector:
                    region=tuple(line['ink'])
                    prior=img.crop(region)
                    changed.paste(255,region)
                for i,s,x,y in line['runs']:
                    actual[line['language']]+=s
                    if vector:
                        attrs={'x':str(x),'y':str(y),'font-family':fs.names[i]}
                        if 'bold' in fs.styles[i]: attrs['font-weight']='bold'
                        if 'italic' in fs.styles[i] or 'oblique' in fs.styles[i]: attrs['font-style']='italic'
                        span=ET.SubElement(el,tag('tspan'),attrs)
                        span.text=s
                    else: draw.text((x,y),s,font=fs.font(i,size),anchor='ls',fill=color)
                if not vector:
                    delta=ImageChops.difference(prior,img.crop(region))
                    require(any(a.getbbox() for a in delta.split()),'invisible text line: '+key)
            expected={k:m['text'][k] if not m.get('delete') else '' for k in order}
            require(actual==expected,'text mismatch')
            result['labels'].append(dict(id=key,old=m['old'],expected=expected,drawn=actual,size=size,lines=lines,box=m['box'],erase=m.get('erase'),deleted=bool(m.get('delete'))))
            if vector:result['labels'][-1]['original_to_canvas']=old_matrix
        if vector:
            file=out/(stem+'.svg')
            ET.ElementTree(root).write(file,encoding='utf-8',xml_declaration=True)
            check=ET.parse(file).getroot()
            require(structural(check,ids)==before,'non-target structure changed')
            result['untouched_sha256']=before
            static_source(check)
            result['visibility']=visible_svg(check,result['labels'],w,h,original,review,p.get('protect',[]))
            for label in result['labels']:
                el=next(e for e in check.iter() if e.get('id')==label['id'])
                require(''.join(el.itertext())==''.join(label['drawn'].values()).replace('\n',''),'SVG readback')
        else:
            file=out/(stem+'.png')
            img.save(file)
            actual=Image.open(file).convert('RGBA')
            for a,b in zip(orig.split(),actual.split()):
                diff=ImageChops.difference(a,b)
                require(not ImageChops.multiply(diff,ImageChops.invert(changed)).getbbox(),'outside pixel change')
            result['outside_changed_pixels']=0
            if review:panels(orig,actual,result['labels'],review)
        result['file']=file.name
        result['output_sha256']=hashlib.sha256(file.read_bytes()).hexdigest()
    (out/'labels_check.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    return report
if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('plan')
    a.add_argument('out')
    z=a.parse_args()
    print(list(run(z.plan,z.out)['versions']))
