"""Locate each native object in slide coordinates, then verify one-use PDF glyphs."""
import math,re,unicodedata
from pptx.oxml.ns import qn


def mul(m,n):
    a,b,c,d,x,y=m
    e,f,g,h,u,v=n
    return a*e+c*f,b*e+d*f,a*g+c*h,b*g+d*h,a*u+c*v+x,b*u+d*v+y


def xy(m,x,y):
    a,b,c,d,u,v=m
    return a*x+c*y+u,b*x+d*y+v


def inverse(m):
    a,b,c,d,x,y=m
    det=a*d-b*c
    if abs(det)<1e-16:raise ValueError('degenerate coordinates')
    return (d/det,-b/det,-c/det,a/det,(c*y-d*x)/det,(b*x-a*y)/det)


def shape_frame(s,parent):
    x,y,w,h=s.left,s.top,s.width,s.height
    if None in (x,y,w,h) or min(w,h)<=0:raise ValueError('missing frame')
    tag='p:grpSpPr/a:xfrm' if hasattr(s,'shapes') else 'p:spPr/a:xfrm'
    t=s._element.find('/'.join(qn(k) for k in tag.split('/')))
    if t is None:t=s._element.find(qn('p:xfrm'))
    get=t.get if t is not None else lambda k:None
    # Rotation is clockwise in both the slide and the PDF screen coordinate system.
    angle=math.radians(int(get('rot') or 0)/60000)
    rx=-1 if get('flipH') in ('1','true') else 1
    ry=-1 if get('flipV') in ('1','true') else 1
    co,si=math.cos(angle),math.sin(angle)
    frame=mul(parent,mul((co*rx,si*rx,-si*ry,co*ry,x+w/2,y+h/2),(1,0,0,1,-w/2,-h/2)))
    if hasattr(s,'shapes'):
        a=t.find(qn('a:chOff')) if t is not None else None
        b=t.find(qn('a:chExt')) if t is not None else None
        if a is None or b is None:raise ValueError('unspecified group transform')
        u,v=w/int(b.get('cx')),h/int(b.get('cy'))
        return mul(frame,(u,0,0,v,-u*int(a.get('x')),-v*int(a.get('y'))))
    return mul(frame,(w,0,0,h,0,0))


def corners(m,box):
    a,b,c,d=box
    return [xy(m,x,y) for x,y in [(a,b),(c,b),(c,d),(a,d)]]


def bounds(points):
    xs,ys=zip(*points)
    return min(xs),min(ys),max(xs),max(ys)


def edges(lengths):
    total=sum(lengths)
    if not lengths or min(lengths)<=0:raise ValueError('invalid cell grid')
    result=[0.]
    for a in lengths:result.append(result[-1]+a/total)
    return result


def normalized(s):
    # Preserve case, in particular mM vs mm and Pa vs pA.
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(s))).replace('−','-').replace('\u00ad','')


def glyph_stream(pg):
    glyphs=[]
    serial=0
    for b in pg.get_text('rawdict',flags=0)['blocks']:
        for ln in b.get('lines',[]):
            serial+=1
            for sp in ln['spans']:
                for g in sp['chars']:
                    a,b0,c,d=g['bbox']
                    # Each raw glyph owns all characters from a ligature expansion.
                    k=len(glyphs)
                    for ch in normalized(g['c']):
                        glyphs.append((ch,(a+c)/2,(b0+d)/2,k,serial,ln.get('dir',(1,0)),(a,b0,c,d)))
    return glyphs


def caps_text(shape,piece):
    """Honor an explicit all-caps placeholder style, never fold scientific symbols."""
    from claim_check import UNIT
    if re.search(r'\d|[%µμ°]|[a-z][A-Z]',piece):return False
    if any(UNIT.fullmatch(t) for t in re.findall(r'[A-Za-z]+',piece)):return False
    for _ in range(3):
        if shape is None:break
        caps={n.get('cap') for n in shape._element.iter() if n.get('cap') is not None}
        if caps:return caps=={'all'}
        shape=getattr(shape,'_base_placeholder',None)
    return False


def build(pg,p,index,text_of,describe_chart):
    from plot_regions import chart_regions
    shapes=p.slides[index].shapes
    base=(pg.mediabox.width/p.slide_width,0,0,pg.mediabox.height/p.slide_height,0,0)
    out=[]
    def walk(shapes,parent,ancestors):
        for s in shapes:
            path=ancestors+[s.shape_id]
            def review(reason):
                out.append(dict(id=s.shape_id,path=path,text='',role='unresolved',found=False,
                                status='review',reason=reason,box_pt=[]))
            try:
                if not (hasattr(s,'shapes') or s.has_table or s.has_chart or text_of(s).strip()):
                    continue
                m=shape_frame(s,parent)
                def add(label,box,role,**extra):
                    if not normalized(label):return
                    poly=corners(m,box)
                    out.append(dict(id=s.shape_id,path=path,text=str(label),role=role,
                                    box_pt=[round(v,2) for v in bounds(poly)],
                                    polygon_pt=[[round(x,2),round(y,2)] for x,y in poly],
                                    _transform=m,_zone=box,**extra))
                if hasattr(s,'shapes'):
                    walk(s.shapes,m,path)
                elif s.has_table:
                    t=s.table
                    xx=edges([c.width for c in t.columns])
                    yy=edges([r.height for r in t.rows])
                    for i,row in enumerate(t.rows):
                        for j,c in enumerate(row.cells):
                            if c.is_spanned:continue
                            a,b=i+c.span_height,j+c.span_width
                            add(c.text,(xx[j],yy[i],xx[b],yy[a]),'table',cell=[i,j],
                                span=[c.span_height,c.span_width],exact=True)
                elif s.has_chart:
                    chart_regions(pg,s,describe_chart(s.chart),m,add,review)
                else:
                    for piece in text_of(s).splitlines():
                        add(piece,(0,0,1,1),'text',caps=caps_text(s,piece))
            except (AttributeError,TypeError,ValueError,KeyError,IndexError,ZeroDivisionError,NotImplementedError) as e:
                review('Inspect native object: '+str(e))
    walk(shapes,base,[])
    return out


def token_options(r,glyphs,cache):
    m=r.pop('_transform')
    a,b,c,d=r.pop('_zone')
    key=normalized(r['text'])
    if m not in cache:
        inv=inverse(m)
        cache[m]=[xy(inv,g[1],g[2]) for g in glyphs]
    local=cache[m]
    ptsx=math.hypot(m[0],m[1])
    ptsy=math.hypot(m[2],m[3])
    strict=r['role']=='table'
    dx,dy=(0,0) if strict else (min((c-a)*.05,2/ptsx),min((d-b)*.05,2/ptsy))
    ids=[i for i,(x,y) in enumerate(local) if a-dx<=x<c+dx and b-dy<=y<d+dy]
    stream=''.join(glyphs[i][0] for i in ids)
    if r.get('exact') and stream!=key:
        # Different PDF writers may emit independent lines in reverse content-stream order.
        # Try physical reading order for unrotated horizontal table text only.
        if len(stream)!=len(key):return []
        lines={}
        for i in ids:lines.setdefault(glyphs[i][4],[]).append(i)
        ids=[i for line in sorted(lines.values(),key=lambda v:(round(local[v[0]][1]*ptsy/3),local[v[0]][0]))
             for i in line]
        stream=''.join(glyphs[i][0] for i in ids)
        if stream!=key:return []
    opts=[]
    if r.get('caps') and key not in stream and key.upper() in stream:
        key=key.upper()
        r['render_style']='all caps'
    pos=stream.find(key)
    while pos>=0:
        use=ids[pos:pos+len(key)]
        pos=stream.find(key,pos+1)
        if any(glyphs[i][3]==glyphs[j][3] for i,j in [(use[0]-1,use[0]),(use[-1]+1,use[-1])]
               if 0<=i<len(glyphs)):
            continue
        # A partial numeric token is not evidence. Never use part of 110 for 10.
        if any(ch.isdigit() for ch in key) and any(
                0<=j<len(glyphs) and glyphs[j][4]==glyphs[i][4] and
                glyphs[i][0].isdigit() and glyphs[j][0] in allowed
                for i,j,allowed in ((use[0],use[0]-1,'0123456789.,+-'),(use[-1],use[-1]+1,'0123456789.,%'))):
            continue
        xs,ys=zip(*(local[i] for i in use))
        x,y=(min(xs)+max(xs))/2,(min(ys)+max(ys))/2
        if not (a<=x<=c and b<=y<=d):continue
        if r.get('axis')=='vertical' and not all(abs(glyphs[i][5][1])>.65 for i in use):
            continue
        if r.get('axis')=='horizontal' and not all(abs(glyphs[i][5][0])>.65 for i in use):
            continue
        if 'anchor_x' in r and abs(x-r['anchor_x'])>r['tol_x']:continue
        if 'anchor_y' in r and abs(y-r['anchor_y'])>r['tol_y']:continue
        score=((x-(a+c)/2)/(c-a))**2+((y-(b+d)/2)/(d-b))**2
        opts.append((score,use))
    return [v for _,v in sorted(opts)]


def match_glyphs(pg,p,index,text_of,describe_chart,norm):
    glyphs=glyph_stream(pg)
    targets=build(pg,p,index,text_of,describe_chart)
    options={}
    cache={}
    for i,r in enumerate(targets):
        if r.get('status')=='review':continue
        options[i]=token_options(r,glyphs,cache)
    used=set()
    lost=[]
    # Constrained regions take precedence. Index ties preserve slide order.
    for i in sorted(options,key=lambda k:(len(options[k]),-len(targets[k]['text']),k)):
        r=targets[i]
        use=next((v for v in options[i] if used.isdisjoint(glyphs[j][3] for j in v)),None)
        r.update(found=bool(use),status='matched' if use else 'missing')
        if not use:
            lost.append([r['id'],r['text']])
            continue
        ids=sorted(set(glyphs[j][3] for j in use))
        used.update(ids)
        actual=bounds([(glyphs[j][1],glyphs[j][2]) for j in use])
        r.update(glyph_ids=ids,actual_centers_pt=[round(v,2) for v in actual])
    return lost,targets
