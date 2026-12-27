"""Apply an explicit, reusable asset map to ID-addressable SVGs. Python >=3.8."""
import argparse, base64, copy, hashlib, json, math, os, re, shutil, subprocess
import tempfile
import csv
import xml.etree.ElementTree as ET
from pathlib import Path

NS = 'http://www.w3.org/2000/svg'
LINK = 'http://www.w3.org/1999/xlink'
ET.register_namespace('', NS)
ET.register_namespace('xlink', LINK)
def tag(name): return '{'+NS+'}'+name
def sha(data): return hashlib.sha256(data).hexdigest()
def require(ok, why):
    if not ok: raise ValueError(why)
def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n',encoding='utf-8')
def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
LOCAL_URL=re.compile(r'''url\(\s*(?P<q>["']?)#(?P<id>[^)"'\s]+)(?P=q)\s*\)''',re.I)
def check_urls(v):
    if not v: return
    rest=LOCAL_URL.sub('',v)
    require(not re.search(r'''@import|url\s*\(''',rest,re.I),'non-local CSS url')

def parse(data):
    require(b'<!ENTITY' not in data.upper(), 'entities unsupported')
    s=ET.fromstring(data)
    require(s.tag==tag('svg'), 'expected SVG namespace')
    for e in s.iter():
        require(e.tag not in [tag('script'),tag('foreignObject')],'active content')
        if e.tag==tag('style'): check_urls(e.text)
        for k,v in e.attrib.items():
            require(not k.lower().startswith('on'),'event handler')
            if k.split('}')[-1]=='href':
                require(v.startswith(('#','data:image/png;base64,','data:image/jpeg;base64,')),'inline local resources first')
            else: check_urls(v)
    table={}
    for e in s.iter():
        if 'id' in e.attrib:
            i=e.attrib['id']
            require(i not in table,'duplicate id '+i)
            table[i]=e
    return s,table
def inspect_svg(data):
    s,t=parse(data)
    return {'sha256':sha(data),'canvas':[s.get(k) for k in ('width','height','viewBox')],
            'ids':{i:[e.tag.split('}')[-1],e.get('transform'),''.join(e.itertext()).strip()[:120]] for i,e in t.items()},
            'labels':[''.join(e.itertext()) for e in s.iter(tag('text'))]}
def asset_svg(data,prefix,protect=()):
    root,ids=parse(data)
    require(root.find('.//'+tag('style')) is None,'inline icon CSS first')
    if 'viewBox' not in root.attrib:
        wh=[float(root.get(k,'0').replace('px','')) for k in ('width','height')]
        require(min(wh)>0,'asset needs viewBox')
        root.set('viewBox','0 0 %g %g'%tuple(wh))
    bounds=[float(s) for s in root.get('viewBox').replace(',',' ').split()]
    require(len(bounds)==4 and all(map(math.isfinite,bounds)) and min(bounds[2:])>0,'asset has invalid viewBox')
    # A standalone SVG starts with black paint and no stroke. Reset inherited
    # presentation values at the boundary but retain every explicit asset choice.
    defaults={'fill':'#000000','stroke':'none','color':'#000000','fill-opacity':'1',
        'stroke-opacity':'1','stroke-width':'1','stroke-linecap':'butt','stroke-linejoin':'miter',
        'stroke-dasharray':'none','stroke-dashoffset':'0','fill-rule':'nonzero','clip-rule':'nonzero',
        'marker-start':'none','marker-mid':'none','marker-end':'none','visibility':'visible',
        'stop-opacity':'1','stop-color':'#000000'}
    for k,v in defaults.items(): root.attrib.setdefault(k,v)
    def local(identifier):
        require(identifier in ids,'missing asset reference '+identifier)
        return prefix+identifier
    for e in root.iter():
        for k,v in list(e.attrib.items()):
            if k=='id': v=prefix+v
            elif k.split('}')[-1]=='href' and v.startswith('#'): v='#'+local(v[1:])
            elif k in ['aria-labelledby','aria-describedby']: v=' '.join(prefix+x for x in v.split())
            else: v=LOCAL_URL.sub(lambda m:'url(#'+local(m['id'])+')',v)
            e.set(k,v)
    shield(root,set(protect))
    return root

def coordinates(text):
    number=r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?"
    require(not re.sub(number,'',text).strip(' ,\n\r\t'),'unsupported coordinates '+text)
    result=list(map(float,re.findall(number,text)))
    require(all(map(math.isfinite,result)),'non-finite coordinates')
    return result

def transformed(points,text):
    function=r'([a-zA-Z]+)\s*\(([^()]*)\)'
    require(not re.sub(function,'',text).strip(' ,\n\r\t'),'unsupported transform '+text)
    # SVG lists are post-multiplied, so the last transform acts on local points first.
    for op,raw in reversed(re.findall(function,text)):
        v=coordinates(raw)
        if op=='matrix' and len(v)==6: a,b,c,d,e,f=v
        elif op=='translate' and len(v) in (1,2): a,b,c,d,e,f=1,0,0,1,v[0],v[1] if len(v)==2 else 0
        elif op=='scale' and len(v) in (1,2): a,b,c,d,e,f=v[0],0,0,v[-1],0,0
        elif op=='rotate' and len(v) in (1,3):
            theta=math.radians(v[0])
            u,t=v[1:] if len(v)==3 else (0,0)
            a=d=math.cos(theta)
            b=math.sin(theta)
            c=-b
            e,f=u-(a*u+c*t),t-(b*u+d*t)
        elif op in ('skewX','skewY') and len(v)==1:
            shift=math.tan(math.radians(v[0]))
            a,b,c,d,e,f=1,shift if op=='skewY' else 0,shift if op=='skewX' else 0,1,0,0
        else: raise ValueError('unsupported transform '+op)
        require(a*d-b*c!=0,'zero area in slot transform')
        points=[(a*x+c*y+e,b*x+d*y+f) for x,y in points]
    return points

def canvas_box(slot,parents,root,box):
    require(len(box)==4 and all(math.isfinite(v) for v in box) and min(box[2:])>0,'invalid local box')
    x,y,w,h=box
    pts=[(x,y),(x+w,y),(x,y+h),(x+w,y+h)]
    target=slot
    while target is not None:
        require(not re.search(r'(^|;)\s*transform\s*:',target.get('style',''),re.I),
                'flatten CSS transforms before placement')
        if target is not root and target.tag==tag("svg"):
            raise ValueError("flatten nested SVG viewports before placement")
        pts=transformed(pts,target.get("transform",""))
        target=parents.get(target)
    if root.get("viewBox"):
        u,v,width,height=coordinates(root.get("viewBox"))
    else:
        u=v=0
        width,height=[float(root.get(k,'0').replace('px','')) for k in ('width','height')]
    require(min(width,height)>0,'need an explicit positive drawing canvas')
    left,top=min(x for x,y in pts),min(y for x,y in pts)
    right,bottom=max(x for x,y in pts),max(y for x,y in pts)
    require(left>=u-1e-6 and top>=v-1e-6 and right<=u+width+1e-6 and bottom<=v+height+1e-6,
            'placement outside canvas '+slot.get('id'))
    return [left,top,right,bottom]

def visible_slot(slot,parents):
    e=slot
    while e is not None:
        values=dict(e.attrib)
        for rule in e.get('style','').split(';'):
            k,_,v=rule.partition(':')
            if k.strip():
                values[k.strip().lower()]=re.sub(r'\s*!\s*important\s*$','',v.strip().lower()).strip()
        require(e.tag not in (tag('defs'),tag('symbol'),tag('mask'),tag('clipPath')),'slot outside drawing')
        require(values.get('display')!='none' and values.get('visibility') not in ('hidden','collapse'),
                'hidden slot or ancestor '+slot.get('id'))
        require(values.get('opacity','1').strip()=='100%' or float(values.get('opacity','1'))==1.,
                'group opacity would alter asset '+slot.get('id'))
        for key in ('mask','clip-path','filter'):
            require(values.get(key,'none')=='none','check group effect '+key+' at '+slot.get('id'))
        e=parents.get(e)
ALLOWED=set('fill stroke stroke-width stroke-dasharray stroke-linecap stroke-linejoin font-family font-size font-weight font-style letter-spacing color opacity fill-opacity stroke-opacity'.split())
PAINT_INHERIT={'fill':'#000000','fill-opacity':'1','fill-rule':'nonzero','stroke':'none',
    'stroke-opacity':'1','stroke-width':'1','stroke-dasharray':'none','stroke-dashoffset':'0',
    'stroke-linecap':'butt','stroke-linejoin':'miter','stroke-miterlimit':'4','visibility':'visible',
    'color':'#000000','clip-rule':'nonzero','marker-start':'none','marker-mid':'none',
    'marker-end':'none','paint-order':'normal'}
PAINT_OWN={'opacity':'1','clip-path':'none','mask':'none','filter':'none',
    'stop-color':'#000000','stop-opacity':'1'}
PAINT_PROTECT=set(PAINT_INHERIT)|set(PAINT_OWN)

def css_props(root):
    """Collect presentation properties declared by source stylesheets."""
    props=set()
    for el in root.iter(tag('style')):
        text=re.sub(r'/\*.*?\*/','',el.text or '',flags=re.S)
        for body in re.findall(r'\{([^{}]*)\}',text):
            for name in re.findall(r'(?:^|;)\s*([a-zA-Z-]+)\s*:',body):
                low=name.lower()
                if low=='all': return set(PAINT_PROTECT)
                if low in PAINT_PROTECT: props.add(low)
    return props

def shield(icon,props):
    """Freeze asset paint in inline declarations so source stylesheets cannot repaint it."""
    if not props: return
    def own_values(e):
        vals={}
        for part in e.get('style','').split(';'):
            k,_,v=part.partition(':')
            k=k.strip().lower()
            if k: vals[k]=v.replace('!important','').strip()
        for prop in PAINT_PROTECT:
            if prop not in vals and prop in e.attrib: vals[prop]=e.get(prop)
        return vals
    targets={ref[1:] for use in icon.iter(tag('use')) for key,ref in use.attrib.items()
             if key.split('}')[-1]=='href' and ref.startswith('#')}
    def walk(e,parent,in_instance=False):
        in_instance=in_instance or e.get('id') in targets
        own=own_values(e)
        values={}
        for prop in props:
            if prop in PAINT_INHERIT:
                # A referenced shape inherits from each <use>, not its
                # lexical parent in <defs>. Retain concrete paint elsewhere.
                default='inherit' if in_instance else parent.get(prop,PAINT_INHERIT[prop])
                values[prop]=own.get(prop,default)
            else:
                values[prop]=own.get(prop,PAINT_OWN[prop])
        kept={}
        for part in e.get('style','').split(';'):
            k,_,v=part.partition(':')
            k=k.strip()
            if k and k.lower() not in props: kept[k]=v.strip()
        for prop in sorted(props):
            kept[prop]=values[prop]+' !important'
        e.set('style',';'.join(k+':'+v for k,v in kept.items()))
        for child in e: walk(child,values,in_instance)
    walk(icon,{})
def style(e,attrs):
    require(attrs and set(attrs)<=ALLOWED, 'invalid style key or empty style')
    # Inline declaration names are case-insensitive; drop old values so the new
    # role actually wins even when the source wrote FILL or Stroke.
    old=[t for t in e.get('style','').split(';') if t.strip() and t.partition(':')[0].strip().lower() not in attrs]
    for k,v in attrs.items():
        v=str(v)
        require(not re.search(r'[;{}]|url\s*\(|!\s*important',v,re.I),'use literal style values')
        e.set(k,v)
        # Inline important beats author stylesheet important rules as well as normal ones.
        old.append(k+':'+v+' !important')
    e.set('style',';'.join(old))
def mount(slot,box,path,code,protect=()):
    require(slot.tag==tag('g'), 'use an isolated g as the replaceable art slot')
    require(not list(slot.iter(tag('text'))),'move labels outside slot first')
    require(len(box)==4 and all(math.isfinite(v) for v in box) and min(box[2:])>0,'invalid local box')
    data=path.read_bytes()
    if path.suffix.lower()=='.svg': icon=asset_svg(data,code,protect)
    else:
        mime='png' if data.startswith(b'\x89PNG\r\n\x1a\n') else 'jpeg' if data.startswith(b'\xff\xd8') else ''
        require(mime,'expected SVG/PNG/JPEG')
        icon=ET.Element(tag('image'),{'{'+LINK+'}href':'data:image/'+mime+';base64,'+base64.b64encode(data).decode()})
        shield(icon,set(protect))
    for k,v in zip(['x','y','width','height'],box): icon.set(k,str(v))
    icon.set('preserveAspectRatio','xMidYMid meet')
    for e in list(slot): slot.remove(e)
    slot.append(icon)
def text_parts(element):
    for node in element.iter():
        require(node.tag in (tag('text'),tag('tspan')),'review text paths or linked text manually')
    def walk(node):
        if node.text:yield node,'text',node.text
        for child in node:
            yield from walk(child)
            if child.tail:yield child,'tail',child.tail
    return list(walk(element))


def glossary(path):
    terms={}
    with path.open('r',encoding='utf-8-sig',newline='') as f:
        rows=csv.DictReader(f)
        require(rows.fieldnames==['old','new'],'terms.csv requires old,new headers')
        for row in rows:
            a,b=row['old'],row['new']
            require(None not in row and a and b and a.strip() and b.strip() and a not in terms,'invalid or duplicate term')
            if a!=b:terms[a]=b
    require(terms and not set(terms).intersection(terms.values()),'resolve ambiguous chained terms')
    def token(word):
        left=r'(?<![A-Za-z0-9_])' if re.match('[A-Za-z0-9_]',word[0]) else ''
        right=r'(?![A-Za-z0-9_])' if re.match('[A-Za-z0-9_]',word[-1]) else ''
        return left+re.escape(word)+right
    # Match new phrases too. A matched canonical label is consumed unchanged.
    pattern=re.compile('|'.join(token(w) for w in sorted(set(terms)|set(terms.values()),key=lambda k:(-len(k),k))))
    return terms,pattern


def rewrite(element,pair=None,lexicon=None):
    slices=text_parts(element)
    original=''.join(m[2] for m in slices)
    if pair is not None:
        require(isinstance(pair,list) and len(pair)==2 and original==pair[0] and
                isinstance(pair[1],str) and original and pair[1].strip(),'wrong source term')
        changes=[(0,len(original),pair[1])]
    else:
        terms,pattern=lexicon
        changes=[(m.start(),m.end(),terms[m[0]]) for m in pattern.finditer(original) if m[0] in terms]
    positions=[]
    start=0
    for node,attr,txt in slices:
        positions.append((node,attr,start,start+len(txt)))
        start+=len(txt)
    expected=original
    for lo,hi,sub in reversed(changes):
        expected=expected[:lo]+sub+expected[hi:]
        for node,attr,u,v in positions:
            if v<=lo or u>=hi:continue
            existing=getattr(node,attr)
            # Retain the formatting of each old span and place any added
            # suffix in the final matched span. Keep non-target text intact.
            piece=sub[max(0,u-lo):None if v>=hi else v-lo]
            setattr(node,attr,existing[:max(0,lo-u)]+piece+existing[min(v,hi)-u:])
    require(''.join(element.itertext())==expected,'text reconstruction failed')
    if lexicon is not None:
        require(not any(m[0] in terms for m in pattern.finditer(expected)),'ambiguous glossary would change twice')
    return [original,expected]


def frozen(tree,slots,styles,terms):
    tree=copy.deepcopy(tree)
    parents={child:parent for parent in tree.iter() for child in parent}
    for e in list(tree.iter()):
        i=e.get('id')
        if i in slots:
            parent=parents.get(e)
            if parent is not None:
                at=list(parent).index(e)
                parent.remove(e)
                parent.insert(at,ET.Element(tag('g'),{'id':i}))
    for e in tree.iter():
        i=e.get('id')
        if i in terms:
            for node,attr,_ in text_parts(e):setattr(node,attr,None)
        if i in slots:
            for x in list(e): e.remove(x)
        if i in styles:
            for k in list(styles[i])+['style']: e.attrib.pop(k,None)
    return sha(ET.tostring(tree))
def preview(svg,png,width):
    if shutil.which('inkscape'):
        cmd=['inkscape',str(svg),'--export-filename='+str(png),'--export-width='+str(width)]
        subprocess.run(cmd,check=True,timeout=90)
        engine='inkscape'
    else:
        import cairosvg
        cairosvg.svg2png(bytestring=svg.read_bytes(),write_to=str(png),output_width=width)
        engine='cairosvg'
    b=png.read_bytes()
    require(b[:8]==b'\x89PNG\r\n\x1a\n' and int.from_bytes(b[16:20],'big')==width,'bad preview')
    return [engine,width,int.from_bytes(b[20:24],'big'),sha(b)]
def prove_visible(root,instances,width,minimum=.50):
    require(0<minimum<=1,'invalid visibility threshold')
    """Compare a preview with and without each instance. A zero difference needs review."""
    try:
        import cairosvg, io
        from PIL import Image, ImageChops
    except (ImportError,OSError):
        return {"status":"manual","reason":"CairoSVG and Pillow required for per-slot checks"}
    def render():
        raster=cairosvg.svg2png(bytestring=ET.tostring(root),output_width=width)
        with Image.open(io.BytesIO(raster)) as im: return im.convert('RGBA')
    ref=render()
    index={e.get("id"):e for e in root.iter() if e.get("id")}
    for item in instances:
        slot=index[item["slot"]]
        mounted=slot[0]
        slot.remove(mounted)
        try: delta=ImageChops.difference(render(),ref)
        finally: slot.append(mounted)
        bands=delta.split()
        changed=bands[0]
        for band in bands[1:]: changed=ImageChops.lighter(changed,band)
        area=sum(changed.histogram()[1:])
        require(area>0,'no visible pixels for '+item['slot'])
        isolated=copy.deepcopy(root)
        lookup={e.get('id'):e for e in isolated.iter() if e.get('id')}
        parents={c:p for p in isolated.iter() for c in p}
        target=lookup[item['slot']]
        while target in parents:
            parent=parents[target]
            for child in list(parent):
                if child is not target and child.tag not in (tag('defs'),tag('style')):parent.remove(child)
            target=parent
        raster=cairosvg.svg2png(bytestring=ET.tostring(isolated),output_width=width)
        with Image.open(io.BytesIO(raster)) as pic:alpha=pic.convert('RGBA').getchannel('A')
        silhouette=sum(alpha.histogram()[1:])
        ratio=area/max(silhouette,1)
        require(silhouette>0 and ratio>=minimum,'insufficient visible fraction '+item['slot'])
        bounds=changed.getbbox()
        u,v,w,h=coordinates(root.get('viewBox')) if root.get('viewBox') else [0,0,float(root.get('width').replace('px','')),float(root.get('height').replace('px',''))]
        scale=min(ref.width/w,ref.height/h)
        x1,y1,x2,y2=item['canvas_bounds']
        dx=(ref.width-scale*w)/2-u*scale
        dy=(ref.height-scale*h)/2-v*scale
        require(bounds[0]>=x1*scale+dx-2 and bounds[1]>=y1*scale+dy-2 and bounds[2]<=x2*scale+dx+2 and bounds[3]<=y2*scale+dy+2,
                'visible pixels outside slot '+item['slot'])
        item.update(changed_pixels=area,isolated_pixels=silhouette,visible_fraction=min(ratio,1.),visible_bounds_px=bounds)
    return {"status":"visible","width":width,"renderer":"CairoSVG"}

def authorized_delta(original,actual,mask_path,width):
    import io,cairosvg
    from PIL import Image,ImageChops
    def rendered(data):
        with Image.open(io.BytesIO(cairosvg.svg2png(bytestring=data,output_width=width))) as im:return im.convert('RGBA')
    a,b=rendered(original),rendered(actual)
    with Image.open(mask_path) as mask:
        require(mask.size==a.size==b.size and mask.mode in ('1','L'),'authorization mask must be binary and match proof size')
        mask=mask.convert('L')
    require(not sum(mask.histogram()[1:255]),'ambiguous mask values')
    outside=ImageChops.invert(mask)
    require(not any(ImageChops.multiply(band,outside).getbbox() for band in ImageChops.difference(a,b).split()),
            'change outside authorized mask')
    return dict(mask_sha256=sha(mask_path.read_bytes()),outside_pixels=0)

def arrow_profile(root,canvas,difference,ends):
    """Project the visible marker delta onto the last transformed segment, in viewBox units."""
    x0,y0,w,h=canvas
    iw,ih=difference.size
    sx,sy=iw/w,ih/h
    aspect=root.get('preserveAspectRatio','xMidYMid meet').strip().split()
    dx=dy=0
    if aspect and aspect[0]!='none':
        require(re.fullmatch(r'x(Min|Mid|Max)Y(Min|Mid|Max)',aspect[0]),'review arrow viewport')
        sx=sy=(max if 'slice' in aspect else min)(sx,sy)
        align={'Min':0,'Mid':.5,'Max':1}
        dx=(iw-sx*w)*align[aspect[0][1:4]]
        dy=(ih-sy*h)*align[aspect[0][-3:]]
    (ax,ay),(ex,ey)=ends[-2:]
    length=math.hypot(ex-ax,ey-ay)
    require(length>0,'zero arrow end segment')
    ux,uy=(ex-ax)/length,(ey-ay)/length
    area=difference.getbbox()
    require(area and area[0]>0 and area[1]>0 and area[2]<iw and area[3]<ih,'arrow tip clipped or invisible')
    x,y,r,b=area
    require((r-x)*(b-y)<=1000000,'review oversized arrow marker')
    mask=difference.load()
    points=[]
    for py in range(y,b):
        for px in range(x,r):
            if not mask[px,py]:continue
            a=(px+.5-dx)/sx+x0-ex
            c=(py+.5-dy)/sy+y0-ey
            points.append((a*ux+c*uy,-a*uy+c*ux))
    left=min(a for a,c in points);right=max(a for a,c in points)
    low=min(c for a,c in points);high=max(c for a,c in points)
    span=right-left;depth=high-low;pixel=max(1/sx,1/sy)
    require(min(span,depth)>=4*pixel and .16<depth/span<5.5,'review unresolved arrow silhouette')
    require(-.36*span-pixel<right<1.35*span+pixel and
            low<-.21*depth and high>.21*depth,'arrow head not centered on its endpoint')
    # The shaft can hide the middle of a filled tip, so use strip extents, not fill area.
    strips=[[]for _ in range(5)]
    for a,c in points:strips[min(4,int(5*(a-left)/span))].append(c)
    require(all(strips),'review disconnected arrow head')
    widths=[max(s)-min(s)+pixel for s in strips]
    nose=(min(strips[-1])+max(strips[-1]))/2
    require(widths[0]>=.80*max(widths) and widths[-1]<.62*widths[0] and
            widths[3]<.82*widths[0] and abs(nose)<.20*depth+pixel and
            min(strips[0])<-.19*depth and max(strips[0])>.19*depth,
            'visible arrow head lacks two rear wings tapering toward the destination')
    return dict(strip_widths=[round(v,4) for v in widths],nose_offset=round(nose,4),
                length=round(span,4),visible_width=round(depth,4))


def relation_proof(root,instances,relations,width=1000):
    if not relations:return []
    import cairosvg,io
    from PIL import Image,ImageChops
    def render():
        with Image.open(io.BytesIO(cairosvg.svg2png(bytestring=ET.tostring(root),output_width=width))) as im:
            layer=im.convert('RGBA')
            paper=Image.new('RGB',im.size,'white')
            paper.paste(layer,mask=layer.getchannel('A'))
            return paper
    def mask(a,b):
        bands=ImageChops.difference(a,b).split()
        return ImageChops.lighter(bands[0],ImageChops.lighter(*bands[1:])).point(lambda x:255 if x>=12 else 0)
    full=render()
    if root.get('viewBox'):
        x0,y0,w,h=coordinates(root.get('viewBox'))
    else:
        x0=y0=0
        w,h=[float(root.get(k,'0').replace('px','')) for k in ('width','height')]
    def gap(p,rect):
        l,t,r,b=rect
        return math.hypot(max(l-p[0],0,p[0]-r),max(t-p[1],0,p[1]-b))

    byid={v.get('id'):v for v in root.iter() if v.get('id')}
    bounds={r['slot']:r['canvas_bounds'] for r in instances}
    parents={v:k for k in root.iter() for v in k}
    results=[]
    def center(b):return ((b[0]+b[2])/2,(b[1]+b[3])/2)
    for link in relations:
        edge=byid.get(link['edge'])
        require(edge is not None and link['from'] in bounds and link['to'] in bounds,'invalid arrow relationship')
        marker=re.fullmatch(r'url\(\s*#([^\)]+)\)',edge.get('marker-end',''))
        require(marker and marker[1] in byid and byid[marker[1]].tag==tag('marker') and not edge.get('marker-start'),'ambiguous arrow head')
        if edge.tag==tag('line'):
            ends=[(float(edge.get('x'+k,'0')),float(edge.get('y'+k,'0'))) for k in ['1','2']]
        else:
            path=edge.get('d','')
            require(re.fullmatch(r'M[\d.eE+, \-]+(?:[LHV][\d.eE+, \-]+)+',path.strip()),'review curved or relative arrow')
            ends=[]
            for op,coords in re.findall(r'([MLHV])([^MLHV]+)',path):
                nums=coordinates(coords)
                if op in 'ML':
                    require(len(nums)%2==0,'arrow coordinates')
                    ends+=list(zip(nums[::2],nums[1::2]))
                else:
                    for coord in nums:
                        x,y=ends[-1]
                        ends.append((coord,y) if op=='H' else (x,coord))
        original=edge
        while edge is not None:
            require(edge is root or edge.tag!=tag('svg'),'review nested arrow viewport')
            require('transform:' not in edge.get('style','').replace(' ','').lower(),'review CSS arrow transform')
            ends=transformed(ends,edge.get('transform',''))
            edge=parents.get(edge)
        a,b=[center(bounds[link[k]]) for k in ('from','to')]
        start,end=ends[0],ends[-1]
        # A label can push the tail beyond the centre bisector. Check
        # orientation, tip ownership and BOTH distances to actual slot edges.
        require(sum((end[k]-start[k])*(b[k]-a[k]) for k in range(2))>0
                and math.dist(end,b)<math.dist(end,a)
                and sum((end[k]-ends[-2][k])*(b[k]-a[k]) for k in range(2))>0,'arrow direction differs from declared endpoints')
        require(all(x0<=x<=x0+w and y0<=y<=y0+h for x,y in ends),'arrow outside canvas '+link['edge'])
        distances=[]
        for pos,key in [(start,'from'),(end,'to')]:
            box=bounds[link[key]]
            distance=gap(pos,box)
            # Permit ordinary whitespace around an icon. Longer leaders need a documented tolerance.
            limit=link.get('max_gap',0.65*min(box[2]-box[0],box[3]-box[1]))
            require(type(limit) in (float,int) and math.isfinite(limit) and limit>=0,'invalid max_gap')
            require(distance<=limit+1e-6,'arrow detached from '+link[key])
            distances.append(round(distance,5))
        # Sample the actual composite, first without the tip, then without the edge.
        # Never write a diagnostic mutation to the returned SVG.
        parent=parents[original]
        index=list(parent).index(original)
        attrib=dict(original.attrib)
        try:
            original.set('marker-end','none')
            line_only=render()
            parent.remove(original)
            absent=render()
        finally:
            original.attrib.clear()
            original.attrib.update(attrib)
            if original not in list(parent):parent.insert(index,original)
        shaft=mask(line_only,absent).histogram()[255]
        visible=mask(full,line_only)
        tip=visible.histogram()[255]
        require(shaft>1 and tip>1,'invisible arrow shaft or tip '+link['edge'])
        profile=arrow_profile(root,(x0,y0,w,h),visible,ends)
        results.append(dict(link,start=start,end=end,endpoint_gaps=distances,shaft_pixels=shaft,tip_pixels=tip,
                            tip_profile=profile))
    return results

def locate(primary,rel,alternates=()):
    """Resolve a relative asset/source path beside the referrer, then in fallback folders."""
    for root in (primary,*alternates):
        p=Path(root)/rel
        if p.is_file():
            return p.resolve()
    raise ValueError('missing file '+str(rel))

CLOSED_SHAPES={'path','rect','circle','ellipse','polygon','polyline','line'}

def as_group(slot):
    """A closed shape used as a stage node becomes an editable group with the same id/transform."""
    if slot.tag==tag('g'):
        return slot
    require(slot.tag.split('}')[-1] in CLOSED_SHAPES and slot.tag.startswith('{'+NS+'}'),
            'use an isolated g or closed shape as the replaceable art slot')
    require(not list(slot),'shape slot must not contain children')
    keep={k:v for k,v in slot.attrib.items() if k in ('id','transform','class')}
    slot.tag=tag('g')
    slot.attrib.clear()
    slot.attrib.update(keep)
    return slot

def name(n):
    require(n and re.fullmatch(r'[\w.-]+',n) and n not in ['.','..'],'unsafe name '+str(n))
    return n
def build(planfile,out):
    planfile=Path(planfile).resolve()
    plan=read(planfile)
    base=planfile.parent
    kitfile=(base/plan['kit']).resolve()
    kit=read(kitfile)
    out=Path(out)
    require(not out.exists() or not any(out.iterdir()),'build to a fresh directory')
    require(plan['figures'] and kit['version'],'specify version and figures')
    assets={}
    for key,a in kit['assets'].items():
        p=locate(kitfile.parent,a['file'],[base])
        digest=sha(p.read_bytes())
        require(a.get('sha256',digest)==digest,'asset changed '+key)
        assets[key]=p
        a.update(file='assets/'+name(key)+p.suffix.lower(),sha256=digest)
    audit=[]
    with tempfile.TemporaryDirectory() as work:
        tmp=Path(work)
        (tmp/'assets').mkdir()
        for k,p in assets.items(): shutil.copyfile(p,tmp/kit['assets'][k]['file'])
        save(tmp/'kit.json',kit)
        for fig in plan['figures']:
            b=locate(base,fig['source'],[kitfile.parent]).read_bytes()
            require(fig.get('sha256',sha(b))==sha(b),'wrong source')
            root,index=parse(b)
            filename=name(fig['name'])
            svg=tmp/(filename+'.svg')
            require(not svg.exists(),'duplicate output')
            require(set(fig['instances'])==set(fig['expected']),'object slot inventory mismatch')
            require(len(fig['instances'])==len(fig['expected']),'duplicate slot')
            slots=set(fig['instances'])
            roles=fig['roles']
            attrs={i:kit['styles'][r] for i,r in roles.items()}
            labels=inspect_svg(b)['labels']
            require(labels==fig.get('labels',labels),'source text mismatch')
            terms=dict(fig.get('terms',{}))
            lex=fig.get('terms_csv',plan.get('terms_csv'))
            require(not (terms and lex),'choose explicit terms or a single glossary')
            if lex:
                dictionary=glossary(locate(base,lex,[kitfile.parent]))
                for node in root.iter(tag('text')):
                    old,new=rewrite(copy.deepcopy(node),lexicon=dictionary)
                    if old!=new:
                        require(node.get('id'),'give the changed text a stable id')
                        terms[node.get('id')]=[old,new]
            protected=frozen(root,slots,attrs,terms)
            protect=css_props(root)
            parents={child:parent for parent in root.iter() for child in parent}
            for i,pair in terms.items():
                e=index[i]
                require(e.tag in [tag('text'),tag('tspan')],'not a text element '+i)
                require(not any(c is not e and c.get('id') in terms for c in e.iter()),'overlapping term targets')
                if lex:require(rewrite(e,lexicon=dictionary)==pair,'glossary drift')
                else:rewrite(e,pair=pair)
            approved=[''.join(e.itertext()) for e in root.iter(tag('text'))]
            records=[]
            for j,(i,c) in enumerate(fig['instances'].items()):
                key=kit['mapping'][c['stage']]
                require(key==fig['expected'][i],'stage/asset mismatch '+i)
                require(i in index,'missing slot '+i)
                as_group(index[i])
                visible_slot(index[i],parents)
                page_rect=canvas_box(index[i],parents,root,c['box'])
                prefix='m%d_'%j
                while any(k.startswith(prefix) for k in index): prefix='_'+prefix
                mount(index[i],c['box'],assets[key],prefix,protect)
                records.append(dict(c,slot=i,asset=key,sha256=kit['assets'][key]['sha256'],canvas_bounds=page_rect))
            for i,a in attrs.items(): style(index[i],a)
            ET.ElementTree(root).write(svg,encoding='utf-8',xml_declaration=True)
            data=svg.read_bytes()
            actual,lookup=parse(data)
            require(set(roles)|slots <= set(lookup),'target disappeared')
            parents={child:parent for parent in actual.iter() for child in parent}
            for i in slots:
                visible_slot(lookup[i],parents)
                require(len(lookup[i])==1 and lookup[i][0].tag in (tag('svg'),tag('image')),'wrong mounted object count')
            require(frozen(actual,slots,attrs,terms)==protected,'locked structure changed')
            require(inspect_svg(data)['labels']==approved,'text changed: assets must be label-free')
            for i,a in attrs.items():
                require(all(lookup[i].get(k)==str(v) for k,v in a.items()),'style mismatch')
            record={'name':filename,'source_sha256':sha(b),'svg_sha256':sha(data),'locked_structure_sha256':protected,
                    'instances':records,'roles':roles,'labels':approved,'terms':terms,'canvas':inspect_svg(data)['canvas']}
            if fig.get('png_width'):
                record['preview']=preview(svg,tmp/(filename+'.png'),int(fig['png_width']))
            width=min(int(fig.get('png_width') or 1000),1600)
            record['visibility']=prove_visible(actual,records,width,fig.get('minimum_visible_fraction',.5))
            require(record['visibility']['status']=='visible','unverified visibility: install CairoSVG and Pillow')
            if fig.get('authorized_mask'):
                record['authorization']=authorized_delta(b,data,locate(base,fig['authorized_mask']),width)
            record['relations']=relation_proof(actual,records,fig.get('relations',[]),width)
            record['relation_status']='declared links checked' if record['relations'] else 'no explicit relation reference'
            audit.append(record)
        save(tmp/'audit.json',audit)
        shutil.copytree(tmp,out,dirs_exist_ok=True)
    return audit
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('file',type=Path,help='SVG to inventory, or plan.json')
    p.add_argument('out',nargs='?')
    a=p.parse_args()
    if a.out:
        print('built',len(build(a.file,a.out)),'figures')
    else: print(json.dumps(inspect_svg(a.file.read_bytes()),ensure_ascii=False,indent=2))
