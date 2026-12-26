"""Locate supported native chart labels using the exported axes, marks and legend keys."""
from decimal import Decimal, ROUND_HALF_UP
import re,math
from pptx.oxml.ns import qn


def format_value(value,fmt):
    f=fmt or 'General'
    v=Decimal(str(value))
    if f.lower()=='general':return format(v,'f').rstrip('0').rstrip('.') if '.' in format(v,'f') else str(v)
    if not re.fullmatch(r'(?:#,##)?0(?:\.0+)?%?',f):raise ValueError('custom data label format')
    pct=f.endswith('%')
    places=len(f.rstrip('%').partition('.')[2])
    y=(v*(100 if pct else 1)).quantize(Decimal(1).scaleb(-places),rounding=ROUND_HALF_UP)
    return format(y,(',' if ',' in f else '')+'.%df'%places)+('%' if pct else '')


def drawing_boxes(pg,m):
    a,b,c,d,x,y=m
    if abs(b)>.01 or abs(c)>.01 or a<=0 or d<=0:raise ValueError('rotated or flipped chart')
    out=[]
    for item in pg.get_drawings():
        l,t,r,h=item['rect']
        rect=((l-x)/a,(t-y)/d,(r-x)/a,(h-y)/d)
        if all(-.018<=k<=1.018 for k in rect):out.append(rect)
    return out


def axes(rects,w,h):
    vert=[r for r in rects if r[3]-r[1]>.29 and (r[2]-r[0])*w<3 and r[0]<.46]
    horiz=[r for r in rects if r[2]-r[0]>.27 and (r[3]-r[1])*h<3 and r[1]>.43]
    joins=[]
    for x,t,r,d in vert:
        for l,u,z,v in horiz:
            if abs(l-x)*w<4 and abs(d-v)*h<4:
                joins.append(((z-x)*(d-t),(x,t,z,d)))
    if not joins:raise ValueError('plot axes cannot be grounded in PDF vectors')
    return max(joins)[1]


def legend_regions(desc,rects,plot,w,h,add,review):
    if not desc.get('legend'):return
    l,t,r,b=plot
    sides={-4152:'right',-4131:'left',-4107:'bottom',-4160:'top'}
    side=sides.get(desc.get('legend_position'))
    if desc.get('legend_position_mode') in ('absent','implicit'):
        # PowerPoint can use bottom for an omitted legend position.
        side=None
    keys=[]
    for x,y,z,v in rects:
        dx=(z-x)*w;dy=(v-y)*h
        if not (2.9<dx<max(35,w*.12) and .3<dy<max(22,h*.08)):continue
        which='right' if x>r+.008 else 'left' if z<l-.015 else 'bottom' if y>b+.04 else 'top' if v<t-.022 else None
        if not which or (side and which!=side):continue
        if not any(abs(x-u[0])*w<2 and abs((y+v)/2-u[1])*h<2 for u in keys):keys.append((x,(y+v)/2,z,which))
    keys.sort(key=lambda q:(round(q[1]*h/6),q[0]))
    if len(keys)<len(desc['series']) or len({q[3] for q in keys})!=1:
        review('legend positions require visible, separable keys')
        return
    for j,(series,(x,y,z,_)) in enumerate(zip(desc['series'],keys)):
        nxt=[u for u,v,_,_ in keys if u>x and abs(v-y)*h<7]
        right=min(nxt) if nxt else 1.
        band=max(10/h,.035)
        add(series['name'],(max(0,z-2/w),max(0,y-band),right,min(1,y+band)),'legend',
            series=j,anchor_y=y,tol_y=band*.78,axis='horizontal')


def axis_ticks(chart,desc,plot,w,h,size,add,review):
    """For declared linear scales bind each printed tick to its own ordinate."""
    scale=desc.get('scale',{})
    low,high,step=[scale.get(k) for k in ('minimum_scale','maximum_scale','major_unit')]
    if None in (low,high,step):return
    axis=chart.value_axis._element
    pos=axis.find(qn('c:tickLblPos'))
    if pos is not None and pos.get('val')=='none':
        review('hidden value ticks on a declared axis')
        return
    if (not high>low or not step>0 or (high-low)/step>120 or
            axis.find('.//'+qn('c:logBase')) is not None or
            pos is not None and pos.get('val') not in ('nextTo','low')):
        review('nonstandard or dense value axis requires inspection')
        return
    l,t,r,b=plot
    low,high,step=map(lambda u:Decimal(str(u)),(low,high,step))
    pitch=(b-t)*float(step/(high-low))
    band=min(pitch*.46,max(6/h,size*.74/h))
    if band*h<2:
        review('value axis labels are too close to distinguish')
        return
    for j in range(int((high-low)/step)+1):
        value=low+j*step
        y=b-float((value-low)/(high-low))*(b-t)
        label=format_value(value,desc.get('tick_format'))
        add(label,(max(0,l-(len(label)+2)*size/w),max(0,y-band),l,min(1,y+band)),
            'axis_tick',tick=j,anchor_y=y,tol_y=band,axis='horizontal')


def trend_labels(pg,xml,series,m,plot,add,review):
    """Independently check linear fits printed on a one-series category chart."""
    def enabled(node,key):
        flag=node.find(qn('c:'+key))
        return flag is not None and flag.get('val','1') not in ('false','0')
    lines=list(xml.iter(qn('c:trendline')))
    active=[v for v in lines if enabled(v,'dispEq') or enabled(v,'dispRSqr')]
    if not active:return
    node=active[0]
    kind=node.find(qn('c:trendlineType'))
    if (len(lines)!=1 or len(series)!=1 or kind is None or kind.get('val')!='linear'
            or node.find(qn('c:intercept')) is not None
            or node.find('.//'+qn('c:tx')) is not None
            or xml.find('.//'+qn('c:dateAx')) is not None):
        review('Review custom or non-simple trendline labels')
        return
    ys=series[0]['values']
    n=len(ys)
    if n<2 or any(v is None or not math.isfinite(v) for v in ys):
        review('Incomplete linear trendline inputs')
        return
    if max(map(abs,ys))>1e140:
        review('Trendline scale needs independent verification')
        return
    # A category plot fits on indices 1..n, not the printed category names.
    center=(n+1)/2
    mean=math.fsum(y/n for y in ys)
    xx=math.fsum((i-center)**2 for i in range(1,n+1))
    yy=math.fsum((v-mean)**2 for v in ys)
    xy=math.fsum((i-center)*(v-mean) for i,v in enumerate(ys,1))
    slope=xy/xx
    offset=mean-slope*center
    w,_,_,h,x,y=m
    l,t,r,b=plot
    labels=[]
    for block in pg.get_text('dict',flags=0)['blocks']:
        for line in block.get('lines',[]):
            x0,y0,x1,y1=line['bbox']
            area=((x0-x)/w,(y0-y)/h,(x1-x)/w,(y1-y)/h)
            if not (l-.01<=area[0]<area[2]<=r+.01 and t-.02<=area[1]<area[3]<=b+.02):continue
            raw=''.join(sp['text'] for sp in line['spans'])
            value=re.sub(r'\s+','',raw.replace('−','-').replace('²','2'))
            labels.append((value,raw,area))
    def agrees(text,target):
        if not math.isfinite(target):return False
        places=len(text.partition('.')[2])
        tol=.5*10**(-places) if places else 0
        return abs(float(text)-target)<=tol+max(1,abs(target))*1e-14
    num=r'(\d+(?:\.\d+)?)'
    def verify(key,role,pattern,expected):
        if not enabled(node,key):return
        hits=[(re.fullmatch(pattern,v),raw,area) for v,raw,area in labels if re.fullmatch(pattern,v)]
        if len(hits)!=1 or not all(agrees(token,ref) for token,ref in zip(hits[0][0].groups(),expected)):
            review('Missing, duplicate or inconsistent printed '+role)
            return
        _,raw,area=hits[0]
        from retain import EQUATION,equation_corner
        corner=equation_corner(xml)
        if corner:
            pos=EQUATION[corner]
            if (abs(area[0]-l-pos[0])>.065 or area[1]<t-.005 or area[3]>t+.18
                    or (key=='dispEq' and abs(area[1]-t-pos[1])>.04)):
                review('Printed '+role+' is not at the requested chart position')
                return
        add(raw,area,role,axis='horizontal',recomputed=list(expected))
    verify('dispEq','trend_equation',r'(?:f\(x\)|y)=([+-]?\d+(?:\.\d+)?)x([+-]\d+(?:\.\d+)?)',(slope,offset))
    verify('dispRSqr','trend_r_squared','R2='+num,((xy/xx)*(xy/yy) if yy else math.nan,))


def chart_regions(pg,s,desc,m,add,review):
    chart=s.chart
    xml=chart._element
    name=desc['kind'].split()[0]
    if name not in ('COLUMN_CLUSTERED','LINE','LINE_MARKERS') or len(chart.plots)!=1:
        review('unverified plot type, category hierarchy or multiple scales')
        return
    cats=desc.get('categories')
    if not cats or len(desc.get('series',[]))==0:
        review('no simple category map')
        return
    from retain import equation_corner
    if desc.get('reverse_y') or (xml.find('.//'+qn('c:manualLayout')) is not None and not equation_corner(xml)) or any(xml.find('.//'+qn('c:'+k)) is not None
                                      for k in ['legendEntry','dispUnits']):
        review('custom axis, display units or manual layout')
        return
    w,h=m[0],m[3]
    rects=drawing_boxes(pg,m)
    l,t,r,b=axes(rects,w,h)
    trend_labels(pg,xml,desc['series'],m,(l,t,r,b),add,review)
    if desc.get('title'):add(desc['title'],(0,0,1,t+.012),'title',axis='horizontal')
    if desc.get('unit'):add(desc['unit'],(0,max(0,t-.04),l,b+.02),'unit',axis='vertical')
    legend_regions(desc,rects,(l,t,r,b),w,h,add,review)
    n=len(cats)
    step=(r-l)/n
    series=desc['series']
    mcount=len(series)
    cp=(chart.category_axis._element.find(qn('c:tickLblPos')))
    if cp is not None and cp.get('val') not in ('nextTo','low'):
        review('hidden or relocated category labels')
        return
    # Estimate tick text height from the actual PDF font sizes just below the baseline.
    sizes=[sp['size'] for block in pg.get_text('dict',flags=0)['blocks'] for ln in block.get('lines',[])
           for sp in ln['spans'] if l-.04<(sp['origin'][0]-m[4])/w<r+.03
           and b<(sp['origin'][1]-m[5])/h<b+.15 and abs(ln['dir'][0])>.9]
    size=min(sizes,default=14)
    axis_ticks(chart,desc,(l,t,r,b),w,h,size,add,review)
    tick_band=max(.055,min(.19,(1.45*size+4)/h))
    if desc.get('x_title'):
        add(desc['x_title'],(l-.06,b+tick_band*.72,min(1,r+.06),min(1,b+tick_band*2.4)),
            'x_title',axis='horizontal',anchor_x=(l+r)/2,tol_x=max(.09,12/w))
    for j,cat in enumerate(cats):
        cx=l+step*((n-j-1 if desc.get('reverse_x') else j)+.5)
        add(cat,(cx-step*.5,b,cx+step*.5,min(1,b+tick_band)),'category',category=j,anchor_x=cx,tol_x=step*.28,
            axis='horizontal')
    labels=desc.get('data_labels')
    scale=desc.get('scale',{})
    if not labels and (name!='COLUMN_CLUSTERED' or not scale.get('maximum_scale') or scale.get('minimum_scale')!=0):return
    if labels and (labels.get('manual') or not labels.get('show_value') or
            any(labels.get(k) for k in ['show_category_name','show_series_name','show_percentage','show_legend_key'])):
        review('point-specific or composite data labels')
        return
    if name!='COLUMN_CLUSTERED':
        review('line point label positions require manual review')
        return
    pos=chart.plots[0]._element.find(qn('c:dLbls')+'/'+qn('c:dLblPos'))
    pos=pos.get('val') if pos is not None else 'outEnd'
    if pos not in ('outEnd','inEnd','ctr','inBase'):
        review('unknown bar label position')
        return
    bars=[q for q in rects if abs(q[3]-b)*h<3 and .009<q[3]-q[1]<=b-t+.008 and
          q[0]>=l-1.8/w and q[2]<=r+1.8/w and .09*step/mcount<q[2]-q[0]<step*1.01]
    bars.sort(key=lambda q:q[0]+q[2],reverse=bool(desc.get('reverse_x')))
    expected=[(i,j,v) for j in range(n) for i,sr in enumerate(series) for v in [sr['values'][j]] if v is not None]
    if len(bars)!=len(expected) or any(v<=0 for i,j,v in expected):
        review('cannot identify each nonzero column uniquely')
        return
    if mcount>1 and (desc.get('overlap',0) or desc.get('reverse_x')):
        review('overlapping or reversed series order')
        return
    span=step/mcount
    for (i,j,value),(x,y,z,_) in zip(expected,bars):
        cx=(x+z)/2
        tick=l+step*((n-j-1 if desc.get('reverse_x') else j)+.5)
        if abs(cx-tick)>step*.48:
            review('bar is outside its category')
            continue
        scale=desc.get('scale',{})
        top=scale.get('maximum_scale')
        if top and scale.get('minimum_scale')==0 and abs((b-y)-(b-t)*value/top)*h>2:
            review('column height conflicts with the declared scale and source value')
        if not labels:continue
        fmt=labels.get('number_format')
        if (not fmt or fmt.lower()=='general') and labels.get('number_format_is_linked'):
            fmt=series[i].get('number_format')
        text=format_value(value,fmt)
        shift=max(.025,min(.088,(size*.60+2.5)/h))
        cy={'outEnd':y-shift,'inEnd':y+shift,'ctr':(y+b)/2,'inBase':b-shift}[pos]
        dy=min(.082,max(7/h,shift*.82))
        add(text,(cx-span*.49,max(0,cy-dy),cx+span*.49,min(1,cy+dy)),'value',
            series=i,category=j,anchor_x=cx,tol_x=span*.24,anchor_y=cy,tol_y=dy,axis='horizontal')
