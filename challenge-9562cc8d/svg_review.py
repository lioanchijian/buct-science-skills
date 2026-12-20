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
    nodes={e.get("id"):e for e in root.iter() if e.get("id")}
    require("plot-window" in nodes, "missing plotting window")
    window = coords(nodes["plot-window"].find(SVG+"path"))
    left,right=min(v[1] for v in window),max(v[1] for v in window)
    top,bottom=min(v[2] for v in window),max(v[2] for v in window)
    x0,x1=marks["xlim"]
    y0,y1=marks["ylim"]
    require(marks["axes"]=="linear" and left<right and top<bottom and x0<x1 and y0<y1,"axis bounds")
    kind=marks["kind"]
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
            require(all(s["color"].lower() in e.get("style","").lower() for e in group.iter(SVG+"use")),
                    "marker color")
        if kind=="interval":
            dot=nodes.get("median-"+str(j))
            require(dot is not None,"missing median")
            close(uses(dot),[points[1]])
        paths=group.findall(SVG+"path")
        if kind=="scatter":
            require(not paths,"unexpected connecting lines")
            continue
        require(len(paths)==1 and s["color"].lower() in paths[0].get("style","").lower(), "stroke or series color")
        vertices=coords(paths[0])
        if kind=="ecdf":
            steps=[points[0]]
            for (x0p,y0p),(x,y) in zip(points,points[1:]):
                steps.extend([(x,y0p),(x,y)])
            points=steps
        close([(x,y) for _,x,y in vertices],points)
        require([i for i,(op,x,y) in enumerate(vertices) if op=="M"]==[0]+s["break_before"],
                "gap linkage")
