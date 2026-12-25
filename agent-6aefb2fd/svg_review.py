"""Read real SVG marks in page coordinates. Only for draw.py's linear axes."""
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


def review(path, marks):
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
    require(marks["axes"]=="linear" and left<right and top<bottom and x0<x1 and y0<y1,"axis bounds")
    kind=marks["kind"]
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
