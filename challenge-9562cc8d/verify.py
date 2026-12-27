"""Stand-alone cross-check: recompute geometry independently from the selected rows."""
from pathlib import Path
import json, sys
from collections import Counter
from math import isclose, floor
from xml.etree import ElementTree as ET
from source import plot_fields, read, prepare, sha, reconcile, check_source_data
from svg_review import review
import charts
from printproof import proof, overplot
from statistics import fmean,stdev


def physical_outputs(folder,rows,meta,c,config,pts=None):
    # SVG/data checks run separately. Rebuild the other formats from source rows.
    import tempfile,fitz
    from PIL import Image,ImageChops,ImageStat
    from draw import render
    def raster(path):
        with Image.open(path) as im:
            im.load()
            rgba=im.convert('RGBA')
            page=Image.new('RGB',rgba.size,'white')
            page.paste(rgba,mask=rgba.getchannel('A'))
            return page
    def page(path):
        with fitz.open(path) as pdf:
            if len(pdf)!=1 or pdf.is_repaired:raise ValueError('invalid figure PDF')
            pix=pdf[0].get_pixmap(matrix=fitz.Matrix(2,2),colorspace=fitz.csRGB,alpha=False)
            return Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
    with tempfile.TemporaryDirectory() as home:
        ref=Path(home)
        if pts is None:charts.render_heatmap(rows,c,ref,meta,config.parent if config else folder)
        else:render(pts,c,ref,meta)
        for file,reader in [('figure.png',raster),('gray.png',raster),('figure.pdf',page)]:
            left,right=reader(folder/file),reader(ref/file)
            if left.size!=right.size:raise ValueError('dimensions differ '+file)
            if ImageChops.difference(left,right).getbbox():raise ValueError('source render differs '+file)
        if (folder/'caption.txt').read_text('utf8')!=(ref/'caption.txt').read_text('utf8'):
            raise ValueError('caption differs from source rows or plot settings')


def check(src, out, config=None):
    load = lambda f: json.loads((out / f).read_text(encoding="utf8"))
    m = load("manifest.json")
    for f, d in m["files"].items():
        if sha(out / f) != d:
            raise ValueError("file changed: " + f)
    c = load("settings.json")
    actual = load("marks.json")
    if config is not None and json.loads(config.read_text(encoding="utf-8-sig")) != c:
        raise ValueError("configuration drift")
    rows, meta = read(src, c)
    if any(m.get(k) != v for k, v in meta.items()):
        raise ValueError("source drift")
    from publication import validate_publication
    files=set(m["files"])
    common={"settings.json","marks.json","figure.svg","figure.pdf","figure.png","gray.png","caption.txt","source_data.csv"}
    if actual.get("print_review")!=proof(out/"figure.svg",c):
        raise ValueError("print review differs from measured SVG")
    if c.get("kind") == "heatmap":
        if not common<=files: raise ValueError("incomplete manifest")
        charts.verify_heatmap(src, out, config, c, m, actual)
        validate_publication(out,c,actual,meta)
        physical_outputs(out,rows,meta,c,config)
        return
    validate_publication(out,c,actual,meta)
    if not common|{"rows.json"}<=files: raise ValueError("incomplete manifest")
    if c.get("mirror"):
        home = (config or src).parent
        if config is None and not (home / c["mirror"]["path"]).exists():
            # draw.py resolves mirror.path against the directory holding plot.json.
            # When verify is called with only the source, try the usual work folders.
            for alt in (Path.cwd(), out.parent, out):
                if (alt / c["mirror"]["path"]).exists():
                    home = alt
                    break
        compare = reconcile(rows, c, home)
        if "comparison.json" not in m["files"] or not compare["match"] or compare != load("comparison.json"):
            raise ValueError("mirror drift")
    if c.get("expected_rows") is not None and len(rows) != c["expected_rows"]:
        raise ValueError("unexpected input size")
    pts, log = prepare(rows, c)
    if log != load("rows.json") or (len(pts), len(rows) - len(pts)) != (m["kept"], m["excluded"]):
        raise ValueError("record lineage")
    if ET.parse(out / "figure.svg").getroot().tag.split("}")[-1] != "svg":
        raise ValueError("SVG root")
    used = []
    groups = actual["series"]
    names = [s["group"] for s in groups]
    if names!=c.get("order",sorted({p["group"] for p in pts})) or len(set(names)) != len(names) or set(names) != {p["group"] for p in pts}:
        raise ValueError("groups")
    kind = actual["kind"]
    if kind != c.get("kind", "scatter" if c.get("x") else "interval"):
        raise ValueError("kind")
    if actual.get("palette") != charts.check_palette([s["color"] for s in actual["series"]]):
        raise ValueError("palette audit mismatch")
    check_source_data(out / "source_data.csv", rows, [p["index"] for p in pts], plot_fields(c, meta["fields"]))
    simple = kind in charts.SIMPLE
    for i, s in enumerate(groups):
        selection = [p for p in pts if p["group"] == s["group"]]
        if kind in ["line", "ecdf"]:
            selection.sort(key=lambda p: p["y" if kind == "ecdf" else "x"])
        ys = [p["y"] for p in selection]
        n = len(ys)
        if s["source_indices"] != [p["index"] for p in selection] or s["ids"] != [
            p["id"] for p in selection
        ]:
            raise ValueError("wrong mark identity")
        if n != s["summary"]["n"]:
            raise ValueError("group size")
        if not simple:
            gaps=[j for j,p in enumerate(selection) if p.get("break_before")]
            if s["break_before"]!=gaps: raise ValueError("wrong gap positions")
        vals=sorted(ys)
        def linear(p):
            z=(n-1)*p
            h=int(z)
            return vals[h]+(z-h)*(vals[min(n-1,h+1)]-vals[h])
        summary=dict(mean=fmean(vals),sd=stdev(vals) if n>1 else None,
                     q1=linear(.25),median=linear(.5),q3=linear(.75))
        for key,expected in summary.items():
            value=s["summary"][key]
            if value!=expected and (expected is None or value is None or not isclose(value,expected,rel_tol=1e-11,abs_tol=1e-12)):
                raise ValueError("summary mismatch: "+key)
        used.extend(s["source_indices"])
        if simple:
            continue
        if kind == "interval":
            ys.sort()

            def q(p):
                z = (n - 1) * p
                k = floor(z)
                return ys[k] + (z - k) * (ys[min(k + 1, n - 1)] - ys[k])

            x = [q(0.25), q(0.5), q(0.75)]
            y = [len(groups) - 1 - i] * 3
        elif kind == "ecdf":
            x = [min(ys)] + sorted(ys)
            y = [k / n for k in range(n + 1)]
        else:
            x, y = [p["x"] for p in selection], ys
        for k, v in [("x", x), ("y", y)]:
            if len(v) != len(s[k]) or not all(
                isclose(a, b, rel_tol=1e-12, abs_tol=1e-12) for a, b in zip(s[k], v)
            ):
                raise ValueError("geometry mismatch: " + k)
    if Counter(used) != Counter(p["index"] for p in pts):
        raise ValueError("source coverage")
    if kind=="scatter" and actual.get("overplot")!=overplot(groups):
        raise ValueError("coincident observation counts or row identities differ")
    if simple:
        charts.verify_simple(actual, pts, c)
        charts.review_svg(out / "figure.svg", actual)
    else:
        review(out/"figure.svg",actual,c)
    physical_outputs(out,rows,meta,c,config,pts)
    print("PASS", kind, len(used), "record links")


if __name__ == "__main__":
    check(*map(Path, sys.argv[1:]))
