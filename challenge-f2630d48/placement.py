"""Coordinate conversion for editable SVG labels, plus visual evidence on a separate work path."""
import math,re
from PIL import Image,ImageChops,ImageDraw

I=(1.,0.,0.,1.,0.,0.)
NUMBER=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?'


def mul(m,n):
    a,b,c,d,e,f=m
    u,v,w,x,y,z=n
    return a*u+c*v,b*u+d*v,a*w+c*x,b*w+d*x,a*y+c*z+e,b*y+d*z+f


def inv(m):
    a,b,c,d,e,f=m
    det=a*d-b*c
    if not all(map(math.isfinite,m)) or abs(det)<1e-12:
        raise ValueError('Singular or invalid SVG transform')
    return d/det,-b/det,-c/det,a/det,(c*f-d*e)/det,(b*e-a*f)/det


def parse(s):
    ans=I
    s=s.strip()
    while s:
        match=re.match(r'([A-Za-z]+)\s*\(([^()]*)\)',s)
        if not match:raise ValueError('Unsupported SVG transform '+s)
        name,raw=match.groups()
        parts=re.split(r'[\s,]+',raw.strip())
        if not all(re.fullmatch(NUMBER,t) for t in parts):raise ValueError('Invalid transform parameters')
        v=list(map(float,parts))
        if name=='translate' and len(v) in (1,2):
            matrix=(1,0,0,1,v[0],v[1] if len(v)>1 else 0)
        elif name=='scale' and len(v) in (1,2):
            matrix=(v[0],0,0,v[-1],0,0)
        elif name=='matrix' and len(v)==6:matrix=v
        elif name=='rotate' and len(v) in (1,3):
            angle=math.radians(v[0])
            co,si=math.cos(angle),math.sin(angle)
            x,y=v[1:] if len(v)==3 else (0,0)
            matrix=(co,si,-si,co,x-co*x+si*y,y-si*x-co*y)
        elif name in ('skewX','skewY') and len(v)==1:
            t=math.tan(math.radians(v[0]))
            matrix=(1,0,t,1,0,0) if name=='skewX' else (1,t,0,1,0,0)
        else:raise ValueError('Unsupported SVG transform '+name)
        ans=mul(ans,matrix)
        s=s[match.end():].strip().lstrip(',').strip()
    inv(ans)
    return ans


def viewport(root,w,h):
    if root.get('transform'):raise ValueError('Resolve SVG root transform first')
    if not root.get('viewBox'):
        def pixels(key):
            t=root.get(key,'').strip()
            if t.endswith('px'):t=t[:-2]
            if not re.fullmatch(NUMBER,t):raise ValueError('Supply SVG dimensions in px or a viewBox')
            return float(t)
        if (pixels('width'),pixels('height'))!=(w,h):raise ValueError('SVG pixel dimensions differ')
        return I
    x,y,a,b=map(float,re.split(r'[,\s]+',root.get('viewBox').strip()))
    if min(a,b)<=0:raise ValueError('Invalid SVG viewBox')
    sx,sy=w/a,h/b
    mode=root.get('preserveAspectRatio','xMidYMid meet').strip().split()
    if mode==['none']:return sx,0,0,sy,-x*sx,-y*sy
    if not (len(mode) in (1,2) and re.fullmatch('x(Min|Mid|Max)Y(Min|Mid|Max)',mode[0])
            and (len(mode)==1 or mode[1] in ('meet','slice'))):
        raise ValueError('Review SVG aspect ratio')
    scale=(max if mode[-1]=='slice' else min)(sx,sy)
    offset={'Min':0,'Mid':.5,'Max':1}
    return (scale,0,0,scale,(w-a*scale)*offset[mode[0][1:4]]-x*scale,
            (h-b*scale)*offset[mode[0][5:]]-y*scale)


def placement(root,el,parents,w,h,horizontal):
    # Parent groups stay in place. Plans describe final, horizontal ink in viewport pixels.
    ancestors=[]
    n=parents[el]
    while n is not root:
        ancestors.append(n)
        n=parents[n]
    full=viewport(root,w,h)
    for n in [root,*reversed(ancestors),el]:
        if re.search(r'(?i)(?:transform|clip-path|filter|mask)\s*:',n.get('style','')):
            raise ValueError('Resolve CSS transforms, clipping or filtering before layout')
        if any(n.get(k,'none')!='none' for k in ('mask','clip-path','filter')):
            raise ValueError('Resolve SVG clip, mask or filter before layout')
        if n is not root and n is not el:full=mul(full,parse(n.get('transform','')))
    old=mul(full,parse(el.get('transform','')))
    a,b,c,d,_,_=old
    if (abs(b)>1e-9 or abs(c)>1e-9 or a<0 or d<0) and not horizontal:
        raise ValueError('Authorize horizontal reflow of rotated or mirrored text with horizontal=true')
    corrected=inv(full)
    return old,('matrix('+' '.join(format(t,'.14g') for t in corrected)+')' if corrected!=I else None)


def panels(before,after,labels,dest,scale=1):
    dest.mkdir(parents=True,exist_ok=False)
    for i,item in enumerate(labels,1):
        boxes=[item['box']]
        if item.get('erase'):boxes.append(item['erase'])
        left=min(b[0] for b in boxes)
        top=min(b[1] for b in boxes)
        right=max(b[0]+b[2] for b in boxes)
        bottom=max(b[1]+b[3] for b in boxes)
        rect=(max(0,math.floor(scale*(left-4))),max(0,math.floor(scale*(top-4))),
              min(before.width,math.ceil(scale*(right+4))),min(before.height,math.ceil(scale*(bottom+4))))
        a,b=before.crop(rect),after.crop(rect)
        width,height=a.size
        if width*height>5000000:raise ValueError('Split the review into smaller label regions')
        diff=ImageChops.difference(a,b)
        mask=diff.getchannel('A')
        for ch in diff.convert('RGB').split():mask=ImageChops.lighter(mask,ch)
        def paper(im):
            p=Image.new('RGB',im.size,'white')
            p.paste(im,mask=im.getchannel('A'))
            return p
        panel=Image.new('RGB',(9*width+12,3*height+22),'#e9edf3')
        pen=ImageDraw.Draw(panel)
        for j,(title,im) in enumerate([('BEFORE',paper(a)),('AFTER',paper(b)),('DIFF',mask.convert('RGB'))]):
            x=j*(width*3+6)
            pen.text((x+3,3),title,fill='#142f48')
            panel.paste(im.resize((width*3,height*3),Image.Resampling.NEAREST if hasattr(Image,'Resampling') else Image.NEAREST),(x,22))
        name='%03d.png'%i
        panel.save(dest/name)
        item['review']=dict(file=dest.name+'/'+name,region_px=rect,zoom=3,changed_pixels=sum(mask.histogram()[1:]))
