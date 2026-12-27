"""Read real SVG marks in page coordinates. Check the scale transform as well as the source data."""
from xml.etree import ElementTree as ET
import math
import re

SVG = "{http://www.w3.org/2000/svg}"
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def require(test, why):
    if not test:
        raise ValueError("SVG geometry: " + why)


def coords(path):
    d = path.get("d", "")
    pattern = r"([ML])\s*("+NUMBER+r")\s+("+NUMBER+r")"
    require(not re.sub(pattern, "", d).strip(" \n\t\rzZ"), "unexpected path mode")
    return [(op, float(x), float(y)) for op,x,y in re.findall(pattern,d)]


def close(actual, expected):
    require(len(actual)==len(expected), f"found {len(actual)} positions, expected {len(expected)}")
    for i,(a,b) in enumerate(zip(actual,expected)):
        require(all(math.isclose(p,q,abs_tol=0.0001,rel_tol=1e-9) for p,q in zip(a,b)),
                f"displaced point {i}")


def review(path, marks, config=None):
    root=ET.parse(path).getroot()
    require(root.tag==SVG+"svg", "document")
    ids=[e for e in root.iter() if e.get("id")]
    nodes={e.get("id"):e for e in ids}
    require(len(nodes)==len(ids), "ambiguous SVG IDs")
    parents={child:parent for parent in root.iter() for child in parent}
    def visible(node):
        style={k.strip():v.strip() for k,v in (item.split(':',1) for item in node.get('style','').split(';') if ':' in item)}
        for k in ('opacity','stroke-opacity'):
            opacity=style.get(k,node.get(k,'1'))
            require(float(opacity.rstrip('%'))>0,'invisible series or legend')
        require(style.get('visibility',node.get('visibility')) not in ('hidden','collapse') and
                style.get('display',node.get('display'))!='none','hidden SVG content')
    def stroke(node):
        style={k.strip():v.strip() for k,v in (item.split(':',1) for item in node.get('style','').split(';') if ':' in item)}
        return style.get('stroke',node.get('stroke','')).lower()
    def series_stroke(node,expected):
        # Matplotlib draws hollow marks. The fill must not mask a wrong edge.
        style={k.strip():v.strip() for k,v in (item.split(':',1) for item in node.get('style','').split(';') if ':' in item)}
        width=style.get('stroke-width',node.get('stroke-width','1'))
        match=re.fullmatch(r'([+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:px|pt)?',width)
        require(match and float(match[1])>0,'invisible or unsupported stroke width')
        return stroke(node)==expected.lower()
    checked=set()
    def fixed_geometry(node):
        # Matplotlib writes untransformed page coordinates for these specific objects.
        # An editor can move a series without changing any individual x or y attribute.
        while node is not None and node not in checked:
            visible(node)
            style=node.get("style","").lower().replace(" ","")
            require(not node.get("transform") and "transform:" not in style,
                    "unexpected transform on data or plot window")
            require(node.get("display") != "none" and "display:none" not in style and
                    node.get("visibility") not in ("hidden","collapse") and "visibility:hidden" not in style,
                    "hidden data or plot window")
            checked.add(node)
            node=parents.get(node)
    for key,group in nodes.items():
        if key.startswith(("data-series-","median-")) or key=="plot-window":
            for node in group.iter():
                fixed_geometry(node)
                if node.tag==SVG+"use":
                    ref=node.get("{http://www.w3.org/1999/xlink}href",node.get("href",""))
                    require(ref.startswith("#") and ref[1:] in nodes,"missing marker definition")
                    fixed_geometry(nodes[ref[1:]])
    require("plot-window" in nodes, "missing plotting window")
    window = coords(nodes["plot-window"].find(SVG+"path"))
    left,right=min(v[1] for v in window),max(v[1] for v in window)
    top,bottom=min(v[2] for v in window),max(v[2] for v in window)
    x0,x1=marks["xlim"]
    y0,y1=marks["ylim"]
    scales=marks['axes']
    if scales=='linear':scales={'x':'linear','y':'linear'}
    require(isinstance(scales,dict) and set(scales)=={'x','y'} and
            all(v in ('log','linear') for v in scales.values()),'scale declaration')
    def scaled(k,v):
        if scales[k]=='linear':return v
        require(v>0,'logarithmic value')
        return math.log10(v)
    x0,x1=scaled('x',x0),scaled('x',x1)
    y0,y1=scaled('y',y0),scaled('y',y1)
    require(left<right and top<bottom and x0<x1 and y0<y1,"axis bounds")
    kind=marks["kind"]
    # Bind each visible value to its own axis, tick anchor and label position.
    evidence=marks.get('axis_labels')
    require(isinstance(evidence,dict) and set(evidence)=={'x','y'},'missing axis evidence')
    if config is not None:
        from publication import axis_label
        ylab=axis_label(config)
        titles={'x':ylab if kind in ('ecdf','interval') else config['xlabel'],
                'y':config.get('probability_label','Cumulative fraction') if kind=='ecdf' else '' if kind=='interval' else ylab}
        require(all(evidence[k]['title']==titles[k] and scales[k]==config.get(k+'scale','linear')
                    for k in 'xy'),'axis titles or scales differ from plan')
    def text_value(element):
        visible(element)
        fixed_geometry(parents[element])
        style=element.get('style','').lower().replace(' ','')
        require('transform:' not in style and 'fill:none' not in style and element.get('fill')!='none',
                'hidden or displaced label')
        return ''.join(element.itertext()).strip()
    def anchor(element):
        tr=element.get('transform','').strip()
        require(not tr or re.fullmatch(r'rotate\([-+]?0(?:\.0+)?(?:[ ,]+('+NUMBER+')[ ,]+('+NUMBER+r'))?\)',tr),
                'unexpected tick rotation or translation')
        return float(element.get('x','nan')),float(element.get('y','nan'))
    for k,lo,hi,start,end in [('x',x0,x1,left,right),('y',y0,y1,bottom,top)]:
        spec=evidence[k]
        ticks=[node for name,node in nodes.items() if name.startswith(k+'tick_') and list(node.iter(SVG+'text'))]
        values=spec['values']
        require(len(ticks)==len(values)==len(spec['labels']) and
                len(ticks)>=(1 if k=='y' and kind=='interval' else 2),k+' tick count')
        owner=parents[ticks[0]]
        require(owner.get('id','').startswith('matplotlib.axis_') and all(parents[t] is owner for t in ticks),
                'tick axis ownership')
        other=[text_value(n) for item in owner if not item.get('id','').startswith(k+'tick_') for n in item.iter(SVG+'text')]
        wanted=[v.strip() for v in spec['title'].splitlines()+[spec['offset']] if v.strip()]
        require(other==wanted,k+' axis title, unit or offset')
        for tick,value,expected in zip(ticks,values,spec['labels']):
            labels=list(tick.iter(SVG+'text'))
            uses=list(tick.iter(SVG+'use'))
            require(len(labels)==1 and len(uses)==1 and text_value(labels[0])==expected.strip(),k+' tick label')
            fixed_geometry(uses[0])
            x,y=anchor(uses[0])
            tx,ty=anchor(labels[0])
            pos=start+(end-start)*(scaled(k,value)-lo)/(hi-lo)
            if k=='x':
                require(abs(x-pos)<.001 and abs(y-bottom)<.001 and abs(tx-x)<.01 and 5<ty-y<20,
                        'displaced x tick or label')
            else:
                require(abs(y-pos)<.001 and abs(x-left)<.001 and 3<x-tx<12 and abs(ty-y)<6,
                        'displaced y tick or label')
    legend=nodes.get('legend_1')
    if marks.get('legend_expected') or legend is not None:
        require(legend is not None,'missing legend')
        for obj in legend.iter():visible(obj)
        texts=[' '.join(''.join(t.itertext()).split()) for t in legend.iter(SVG+'text')]
        expected=[' '.join((str(s['group'])+' (n='+str(len(s['source_indices']))+')').split()) for s in marks['series']]
        require(texts==expected,'legend group or sample size mismatch')
        handles=[item for item in legend if item.get('id','').startswith('line2d_')]
        require(len(handles)==len(expected),'legend handle count')
        for h,s in zip(handles,marks['series']):
            colors=[stroke(item) for item in h.iter() if stroke(item)]
            require(colors and all(v==s['color'].lower() for v in colors),'legend stroke does not match series')
    def project(x,y):
        x,y=scaled('x',x),scaled('y',y)
        return left+(x-x0)*(right-left)/(x1-x0),bottom-(y-y0)*(bottom-top)/(y1-y0)
    def uses(g):
        return [(float(e.get("x")),float(e.get("y"))) for e in g.iter(SVG+"use")]
    require(sum(k.startswith("data-series-") for k in nodes)==len(marks["series"]), "series count")
    for j,s in enumerate(marks["series"]):
        group=nodes.get("data-series-"+str(j))
        require(group is not None,"missing series")
        points=[project(x,y) for x,y in zip(s["x"],s["y"])]
        require(all(left-1e-5<=x<=right+1e-5 and top-1e-5<=y<=bottom+1e-5 for x,y in points),"outside axes")
        if kind in ("line","scatter"):
            close(uses(group),points)
            for marker in group.iter(SVG+'use'):
                ref=marker.get('{http://www.w3.org/1999/xlink}href',marker.get('href',''))[1:]
                require(stroke(nodes[ref]) in ('',s['color'].lower()),'marker definition stroke mismatch')
            require(all(series_stroke(e,s["color"]) for e in group.iter(SVG+"use")),
                    "marker color")
        if kind=="interval":
            dot=nodes.get("median-"+str(j))
            require(dot is not None,"missing median")
            close(uses(dot),[points[1]])
        paths=group.findall(SVG+"path")
        if kind=="scatter":
            require(not paths,"unexpected connecting lines")
            continue
        require(len(paths)==1 and series_stroke(paths[0],s["color"]), "stroke or series color")
        vertices=coords(paths[0])
        if kind=="ecdf":
            steps=[points[0]]
            for (x0p,y0p),(x,y) in zip(points,points[1:]):
                steps.extend([(x,y0p),(x,y)])
            points=steps
        close([(x,y) for _,x,y in vertices],points)
        require([i for i,(op,x,y) in enumerate(vertices) if op=="M"]==[0]+s["break_before"],
                "gap linkage")
