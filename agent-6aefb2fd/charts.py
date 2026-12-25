"""Bar, box, histogram and correlation-heatmap renderers sharing draw.py's row model and export gates."""
import json
import math
import platform
import re
import warnings
from statistics import mean, median, stdev

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from publication import axis_label, choose_font, publish
from PIL import Image
from printproof import proof, wrap_if_needed

from source import plot_fields, read, save, sha, by_group, reconcile, cell, write_source_data, check_source_data

STYLE = [
    ("#0072B2", "o", "-"),
    ("#CC8B00", "s", "--"),
    ("#009E73", "^", "-."),
    ("#B1578F", "D", ":"),
    ("#C9570F", "X", (0, (5, 2, 1, 2, 1, 2))),
    ("#272535", "v", (0, (6, 2))),
    ("#763E7F", "P", (0, (2, 2))),
    ("#65BFDC", "h", (0, (6, 2, 2, 2))),
]
SIMPLE = ("bar", "box", "hist")


def _rgb(h):
    return [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]


def _linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


_CVD = {
    "deuteranopia": [[0.29275, 0.70725, 0], [0.29275, 0.70725, 0], [0, 0, 1]],
    "protanopia": [[0.1451, 0.8549, 0], [0.1451, 0.8549, 0], [0, 0, 1]],
}


def _simulate(color, matrix):
    r = [_linear(x) for x in _rgb(color)]
    out = [sum(matrix[i][j] * r[j] for j in range(3)) for i in range(3)]
    return [12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055 for x in out]


def _min_distance(colors):
    if len(colors) < 2:
        return 255.0
    best = float("inf")
    for i, a in enumerate(colors):
        for b in colors[i + 1:]:
            best = min(best, sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5 * 255)
    return best


def _lstar(color):
    r, g, b = [_linear(x) for x in _rgb(color)]
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y


def palette_audit(colors):
    """Pairwise RGB separation under normal, deuteranopia and protanopia vision plus L* span."""
    rgb = [_rgb(c) for c in colors]
    return dict(
        normal=round(_min_distance(rgb), 2),
        deuteranopia=round(_min_distance([_simulate(c, _CVD["deuteranopia"]) for c in colors]), 2),
        protanopia=round(_min_distance([_simulate(c, _CVD["protanopia"]) for c in colors]), 2),
        luminance_range=round(max(map(_lstar, colors)) - min(map(_lstar, colors)), 2) if len(colors) > 1 else 100.0,
    )


def check_palette(colors):
    report = palette_audit(colors)
    if (report["normal"] < 40 or report["deuteranopia"] < 25 or report["protanopia"] < 25
            or (len(colors) > 1 and report["luminance_range"] < 10)):
        raise ValueError("palette separation below threshold: " + json.dumps(report))
    return report


def q3(vals):
    """Use the same inclusive quartile operations as draw.stats; verification stays independent."""
    from statistics import quantiles
    if len(vals)==1:
        return (vals[0],)*3
    low,_,high=quantiles(vals,method="inclusive")
    return low,median(vals),high


def _init(c, width, height, dpi, labels):
    font = choose_font(c,labels)
    mpl.rcParams.update(
        {
            "font.family": font,
            "font.size": 9,
            "legend.fontsize": 8,
            "pdf.fonttype": 42,
            "svg.fonttype": "none",
            "svg.hashsalt": "figure-audit",
            "path.simplify": False,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "text.color": "#172b3d",
            "axes.labelcolor": "#172b3d",
            "axes.edgecolor": "#536572",
            "axes.linewidth": 0.7,
        }
    )
    return font, plt.subplots(figsize=(width / 25.4, height / 25.4), dpi=dpi, constrained_layout=True)


def _export(fig, ax, c, out, dpi, width, height, font, marks, caption, profile):
    ax.patch.set_gid("plot-window")
    ax.set_axisbelow(True)
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Glyph .* missing.*")
        warnings.filterwarnings("error", message=".*constrained_layout.*")
        if marks['kind'] in ('bar','box'):
            wrap_if_needed(fig,ax)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        for axis in [ax.xaxis, ax.yaxis]:
            boxes = [t.get_window_extent(renderer) for t in axis.get_ticklabels()
                     if t.get_visible() and t.get_text()]
            boxes = [b for b in boxes if b.overlaps(ax.bbox.expanded(2, 2))]
            if any(a.overlaps(b) for a, b in zip(boxes, boxes[1:])):
                raise ValueError("overlapping ticks: increase size or reduce ticks")
        if marks["kind"]=="heatmap":
            for t in ax.texts:
                if (t.get_gid() or "").startswith("data-cell-"):
                    b=t.get_window_extent(renderer)
                    if b.width*len(marks["variables"])>ax.bbox.width*.97 or b.height*len(marks["variables"])>ax.bbox.height*.97:
                        raise ValueError("cell annotation too large; enlarge figure or set annot=false")
        extent = fig.get_tightbbox(renderer)
        if (min(extent.x0, extent.y0) < -0.001 or extent.x1 > fig.get_figwidth() + 0.001
                or extent.y1 > fig.get_figheight() + 0.001):
            raise ValueError("labels or legend clipped")
        for fmt, meta in [("png", {}), ("pdf", {"CreationDate": None}), ("svg", {"Date": None})]:
            fig.savefig(out / ("figure." + fmt), dpi=dpi, metadata=meta)
            if fmt=="png" and marks["kind"]=="heatmap":
                marks["heatmap_window_px"]=[float(x) for x in (
                    ax.bbox.x0,fig.bbox.height-ax.bbox.y1,ax.bbox.x1,fig.bbox.height-ax.bbox.y0)]
    plt.close(fig)
    with Image.open(out / "figure.png") as im:
        pixels = im.size
        if any(abs(w - v / 25.4 * dpi) > 1.01 for w, v in zip(pixels, [width, height])):
            raise ValueError("unexpected raster geometry")
        if abs(im.info.get("dpi", (0,))[0] - dpi) > 1:
            raise ValueError("DPI missing")
        gray = im.convert("L")
        if gray.getextrema()[0] > 220:
            raise ValueError("blank output")
        gray.save(out / "gray.png", dpi=(dpi, dpi))
    pdf = (out / "figure.pdf").read_bytes()
    if not pdf.startswith(b"%PDF") or b"/FontFile2" not in pdf or b"/Subtype /Type3 " in pdf:
        raise ValueError("verify embedded TrueType font")
    marks.update(kind=marks["kind"], dpi=dpi, pixels=pixels, size_mm=[width, height], font=font,
                 print_review=proof(out/"figure.svg",c),
                 axes="linear", xlim=list(ax.get_xlim()), ylim=list(ax.get_ylim()),
                 python=platform.python_version(), matplotlib=mpl.__version__)
    publish(out,c,profile,marks,caption)


def _t975(df):
    from scipy import stats as s
    return float(s.t.ppf(0.975, df))


def render_simple(points, c, out, profile, kind):
    groups = by_group(points, c)
    if len(groups) > len(STYLE):
        raise ValueError("facet more than eight groups")
    dpi = int(c.get("dpi", 320))
    width, height = c.get("size_mm", [165, 105])
    if dpi < 300 or min(width, height) < 45:
        raise ValueError("DPI or size too small")
    ylab = axis_label(c)
    font, (fig, ax) = _init(c, width, height, dpi, [name for name,g in groups])
    if c.get("title"):
        ax.set_title(c["title"], loc="left", pad=12, fontweight="bold", fontsize=11)
    mappings = []
    names = [name for name, g in groups]
    if kind == "bar":
        stat = c.get("stat", "mean")
        if stat not in ("mean", "median", "sum", "count"):
            raise ValueError("bar stat must be mean, median, sum or count")
        error = c.get("error", "sd" if stat == "mean" else "none")
        if error not in ("sd", "se", "ci95", "none"):
            raise ValueError("bar error must be sd, se, ci95 or none")
        if stat != "mean" and error != "none":
            raise ValueError("sd, se and t intervals apply only to the mean; use error=none for other statistics")
        values, errs, ns = [], [], []
        for j, (name, g) in enumerate(groups):
            ys = [p["y"] for p in g]
            n = len(ys)
            if stat == "mean":
                v = mean(ys)
            elif stat == "median":
                v = median(ys)
            elif stat == "sum":
                v = math.fsum(ys)
            else:
                v = float(n)
            e = None
            if error != "none":
                if n < 2:
                    raise ValueError("error bar needs at least two observations")
                sd = stdev(ys)
                if error == "sd":
                    e = sd
                elif error == "se":
                    e = sd / math.sqrt(n)
                elif n < 2 or sd == 0:
                    raise ValueError("ci95 needs variable observations")
                else:
                    e = _t975(n - 1) * sd / math.sqrt(n)
            values.append(v)
            errs.append(0.0 if e is None else e)
            ns.append(n)
            color, marker, _ = STYLE[j]
            kw = dict(width=0.62, color=color, edgecolor="white", linewidth=0.8, label=f"{name}  (n={n})")
            if e is not None:
                kw.update(yerr=[[e], [e]], error_kw=dict(ecolor="#172b3d", capsize=3, lw=1.0))
            bars = ax.bar([j], [v], **kw)
            if e is not None:
                vertical = bars.errorbar.lines[2][0]
                a,b = vertical.get_segments()[0]
                if not np.allclose((a,b), ((j,v-e),(j,v+e)), rtol=1e-12, atol=1e-12):
                    raise ValueError("error interval geometry")
                vertical.set_gid(f"error-bar-{j}")
            for k, patch in enumerate(bars.patches):
                patch.set_gid(f"data-bar-{j}-{k}")
            lo, med, hi = q3(ys)
            mappings.append(dict(group=name, n=n, stat=stat, value=v, error=error,
                                 error_half=None if e is None else e,
                                 summary=dict(n=n, mean=mean(ys), sd=stdev(ys) if n > 1 else None,
                                              median=med, q1=lo, q3=hi),
                                 source_indices=[p["index"] for p in g], ids=[p["id"] for p in g],
                                 x=[j], y=[v], color=color))
        ax.set_xticks(range(len(names)), [f"{n}  (n={k})" for n, k in zip(names, ns)], rotation=0)
        if min(v - e for v, e in zip(values, errs)) >= 0:
            ax.set_ylim(bottom=0)
        ax.axhline(0, color="#536572", lw=0.8, zorder=0)
        ax.set_xlabel(c.get("xlabel", c.get("group", "Group")))
        ax.set_ylabel(ylab)
        ax.grid(axis="y", color="#dbe1e5", lw=0.55)
        explanation = {"none":"No error bars.", "sd":"Bars include ±1 sample standard deviation.",
                       "se":"Bars include ±1 standard error of the mean.",
                       "ci95":"Bars include a two-sided 95% Student t interval for each mean (independent observations and a suitable normal approximation required)."}[error]
        caption = (f"{ylab}. Bars show the {stat} per category. {explanation} "
                   + ", ".join(f"{s['group']} (n={s['n']})" for s in mappings) + ".")
        marks = dict(kind="bar", series=mappings, stat=stat, error=error)
    elif kind == "box":
        rows, positions = [], []
        for j, (name, g) in enumerate(groups):
            ys = [p["y"] for p in g]
            lo, med, hi = q3(ys)
            iqr = hi - lo
            fence_lo, fence_hi = lo - 1.5 * iqr, hi + 1.5 * iqr
            inside = [(y, p) for y, p in zip(ys, g) if fence_lo <= y <= fence_hi]
            outl = [(y, p) for y, p in zip(ys, g) if not (fence_lo <= y <= fence_hi)]
            rows.append(dict(med=med, q1=lo, q3=hi,
                             whislo=min((y for y, _ in inside), default=lo),
                             whishi=max((y for y, _ in inside), default=hi),
                             fliers=[y for y, _ in outl], label=f"{name}  (n={len(ys)})"))
            positions.append(j)
            color, marker, _ = STYLE[j]
            mappings.append(dict(group=name, summary=dict(n=len(ys), mean=mean(ys),
                                                         sd=stdev(ys) if len(ys) > 1 else None,
                                                         median=med, q1=lo, q3=hi),
                                 fences=[fence_lo, fence_hi], whiskers=[rows[-1]["whislo"], rows[-1]["whishi"]],
                                 outliers=[p["index"] for _, p in outl],
                                 source_indices=[p["index"] for p in g], ids=[p["id"] for p in g],
                                 x=[j], y=[med], color=color))
        arts = ax.bxp(rows, positions=positions, widths=0.52, showfliers=True, patch_artist=True)
        for j in range(len(rows)):
            color = STYLE[j][0]
            arts["boxes"][j].set(facecolor=color, alpha=0.30, edgecolor=color, linewidth=1.2)
            arts["boxes"][j].set_gid(f"data-box-{j}")
            arts["medians"][j].set(color="#172b3d", linewidth=1.8)
            arts["medians"][j].set_gid(f"median-{j}")
            for w in arts["whiskers"][2 * j:2 * j + 2]:
                w.set(color=color, linewidth=1.1)
            for cap in arts["caps"][2 * j:2 * j + 2]:
                cap.set(color=color, linewidth=1.1)
        # bxp returns one Line2D per box (possibly empty), in input order
        for j, f in enumerate(arts["fliers"]):
            f.set(marker=STYLE[j][1], markerfacecolor="white", markeredgecolor=STYLE[j][0], markersize=4.2)
        if c.get("points", True):
            rng = np.random.default_rng(0)
            for j, (name, g) in enumerate(groups):
                ax.scatter(j + rng.uniform(-0.13, 0.13, len(g)), [p["y"] for p in g], s=8, alpha=0.35,
                           color=STYLE[j][0], zorder=3, linewidths=0)
        ax.set_xticks(range(len(names)), [f"{n}  (n={len(g)})" for n, g in groups])
        ax.set_xlabel(c.get("xlabel", c.get("group", "Group")))
        ax.set_ylabel(ylab)
        ax.grid(axis="y", color="#dbe1e5", lw=0.55)
        ax.set_xlim(-0.6, len(names) - 0.4)
        caption = (f"{ylab}. Boxes span Q1 to Q3 with a median line; whiskers reach the most extreme observations "
                   "within 1.5 IQR. " + ("All included records are shown as points. " if c.get("points",True)
                                          else "The individual observation overlay is disabled. ")
                   + ", ".join(f"{s['group']} (n={s['summary']['n']})" for s in mappings) + ".")
        marks = dict(kind="box", series=mappings)
    else:  # hist
        bins = c.get("bins", "auto")
        density = bool(c.get("density", False))
        ally = [p["y"] for p in points]
        if isinstance(bins, int):
            if bins < 1:
                raise ValueError("bins must be positive")
            edges = np.histogram_bin_edges(ally, bins=bins)
        elif bins in ("auto", "fd", "doane", "scott", "stone", "rice", "sturges", "sqrt"):
            edges = np.histogram_bin_edges(ally, bins=bins)
        else:
            raise ValueError("unsupported bins rule")
        for j, (name, g) in enumerate(groups):
            ys = [p["y"] for p in g]
            counts, _ = np.histogram(ys, bins=edges, density=density)
            color, _, _ = STYLE[j]
            fill = ax.stairs(counts, edges, fill=True, alpha=0.28, color=color, baseline=0)
            fill.set_gid(f"data-series-{j}-fill")
            line = ax.stairs(counts, edges, fill=False, color=color, linewidth=1.6, label=f"{name}  (n={len(g)})")
            line.set_gid(f"data-series-{j}")
            lo, med, hi = q3(ys)
            mappings.append(dict(group=name, n=len(g), counts=[float(x) for x in counts], edges=[float(x) for x in edges],
                                 density=density,
                                 summary=dict(n=len(g), mean=mean(ys), sd=stdev(ys) if len(ys) > 1 else None,
                                              median=med, q1=lo, q3=hi),
                                 source_indices=[p["index"] for p in g], ids=[p["id"] for p in g],
                                 x=[float(x) for x in edges], y=[float(x) for x in counts], color=color))
        ylab2 = c.get("density_label", "Density") if density else c.get("count_label", "Count")
        ax.set_xlabel(ylab)
        ax.set_ylabel(ylab2)
        ax.set_xlim(float(edges[0]) - 0.02 * (edges[-1] - edges[0] or 1), float(edges[-1]) + 0.02 * (edges[-1] - edges[0] or 1))
        ax.set_ylim(bottom=0)
        ax.grid(axis="y", color="#dbe1e5", lw=0.55)
        if c.get("group"):
            above=not c.get("title")
            ax.legend(loc="lower center" if above else "upper center",bbox_to_anchor=(.5,1.01 if above else -.23),
                      ncol=min(len(groups),2),frameon=False)
        caption = (f"{ylab}. " + ("Overlaid" if len(groups) > 1 else "Single") + f" histogram with {len(edges) - 1} bins "
                   f"({bins} rule), {'density' if density else 'counts'} on the vertical axis. "
                   + ", ".join(f"{s['group']} (n={s['n']})" for s in mappings) + ".")
        marks = dict(kind="hist", series=mappings, bins=bins, density=density)
    if profile:
        caption += f" Source {profile['source']}. Included {len(points)} of {profile['n']} records, excluded {profile['n'] - len(points)}."
    if c.get("rule_ref"):
        caption += " Selection rules follow " + c["rule_ref"].rstrip(".。") + "."
    if kind == "bar":
        caption += " Displayed values are " + ", ".join(f"{s['group']} {s['value']:.6g}" for s in mappings) + "."
    if kind == "box":
        caption += " Medians are " + ", ".join(f"{s['group']} {s['summary']['median']:.6g}" for s in mappings) + "."
    marks["palette"] = check_palette([s["color"] for s in mappings])
    _export(fig, ax, c, out, dpi, width, height, font, marks, caption, profile)
    return mappings


def _ranks(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    out = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            out[order[k]] = r
        i = j + 1
    return out


def _pearson(x, y):
    def center(values):
        # Remove a common offset before computing the mean. Scale first only for opposite-sign extremes.
        delta = [a-values[0] for a in values]
        if not all(map(math.isfinite,delta)):
            peak=max(map(abs,values))
            delta = [a/peak-values[0]/peak for a in values]
        span = max(map(abs,delta))
        if span == 0: return None
        scaled=[d/span for d in delta]
        m=math.fsum(scaled)/len(scaled)
        return [v-m for v in scaled]
    if len(x)!=len(y) or len(x)<2: return None
    a,b=center(x),center(y)
    if a is None or b is None:
        return None
    r = math.fsum(i*j for i,j in zip(a,b)) / math.sqrt(math.fsum(i*i for i in a)*math.fsum(j*j for j in b))
    return max(-1.0, min(1.0, r))


def parse_matrix(rows, c):
    variables = c.get("variables")
    if not isinstance(variables, list) or len(variables) < 2 or len(set(variables)) != len(variables) or not all(isinstance(v, str) and v for v in variables):
        raise ValueError("heatmap needs at least two distinct variable names")
    if any("|" in v for v in variables):
        raise ValueError("rename heatmap variables containing the source-pair delimiter |")
    absent = [v for v in variables if v not in rows[0]]
    if absent:
        raise ValueError("unmapped heatmap variables: " + str(absent))
    missing = c.get("missing", {})
    records = []
    for i, r in enumerate(rows, 1):
        values, omitted = {}, {}
        for v in variables:
            raw = cell(r[v]).strip()
            if not raw or raw in missing.get(v, []):
                omitted[v]='blank' if not raw else 'declared_missing'
                values[v] = None
                continue
            try:
                x = float(raw.replace("−", "-"))
                if not math.isfinite(x):
                    values[v]=None
                    omitted[v]='nonfinite'
                    continue
            except ValueError:
                values[v] = None
                omitted[v]='not_numeric'
                continue
            values[v] = x
        records.append(dict(index=i, id=cell(r[c["id"]]) if c.get("id") else str(i), values=values, omitted=omitted))
    method = c.get("method", "pearson")
    if method not in ("pearson", "spearman"):
        raise ValueError("heatmap method must be pearson or spearman")
    k = len(variables)
    matrix, counts, used = [], [], {}
    for a in range(k):
        row, cnt = [], []
        for b in range(k):
            pairs = [(rec["index"], rec["values"][variables[a]], rec["values"][variables[b]])
                     for rec in records if rec["values"][variables[a]] is not None and rec["values"][variables[b]] is not None]
            n = len(pairs)
            used[variables[a], variables[b]] = [x[0] for x in pairs]
            cnt.append(n)
            if n < 3:
                row.append(None)
                continue
            xs, ys = [p[1] for p in pairs], [p[2] for p in pairs]
            if method == "spearman":
                xs, ys = _ranks(xs), _ranks(ys)
            row.append(_pearson(xs, ys))
        matrix.append(row)
        counts.append(cnt)
    return variables, matrix, counts, used, method, records


def heat_color(r,cmap="cividis"):
    if cmap not in ("cividis","RdBu_r"):
        raise ValueError("For correlations use cividis or RdBu_r with fixed [-1,1] limits")
    return mpl.colors.to_hex(plt.get_cmap(cmap)(mpl.colors.Normalize(-1,1)(r)))


def heat_ink(r,cmap="cividis"):
    # Compare both candidate inks against the actual 8-bit color used for the cell.
    rgb = mpl.colors.to_rgb(heat_color(r,cmap))
    light = sum(k*_linear(v) for k,v in zip((0.2126,0.7152,0.0722),rgb))
    ratio,ink=max(((light+0.05)/0.05,"#000000"),(1.05/(light+0.05),"#ffffff"))
    return ink,round(ratio,4)


def heat_contrast(matrix,annot,cmap="cividis"):
    if not annot: return {"annotated": False}
    ratios=[[heat_ink(x,cmap)[1] for x in row] for row in matrix]
    return {"annotated":True,"minimum":min(map(min,ratios)),"ratios":ratios}


def omissions(records):
    return [dict(index=r["index"], variable=k, reason=v) for r in records for k,v in r["omitted"].items()]


def render_heatmap(rows, c, out, profile, config_parent):
    variables, matrix, counts, used, method, records = parse_matrix(rows, c)
    bad = [(variables[i], variables[j]) for i in range(len(variables)) for j in range(len(variables)) if matrix[i][j] is None]
    if bad:
        raise ValueError("insufficient complete pairs or zero variation for " + str(bad[0]))
    dpi = int(c.get("dpi", 320))
    width, height = c.get("size_mm", [165, 105])
    if dpi < 300 or min(width, height) < 45:
        raise ValueError("DPI or size too small")
    k = len(variables)
    font, (fig, ax) = _init(c, width, height, dpi, variables)
    if c.get("title"):
        ax.set_title(c["title"], loc="left", pad=12, fontweight="bold", fontsize=11)
    cmap=c.get("cmap","cividis")
    heat_color(0,cmap)
    im=mpl.cm.ScalarMappable(norm=mpl.colors.Normalize(-1,1),cmap=cmap)
    im.set_array(np.asarray(matrix))
    ax.set_xlim(-0.5,k-0.5)
    ax.set_ylim(k-0.5,-0.5)
    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03)
    if cbar.solids is not None:
        cbar.solids.set_rasterized(False)
        # Opaque scale only. Avoid hairlines between adjacent vector strips in PDF viewers.
        cbar.solids.set_edgecolor('face')
    cbar.set_label(("Pearson r" if method == "pearson" else "Spearman rho") +
                   (": dark = -1, light = +1" if cmap=="cividis" else ": blue = -1, red = +1"))
    ax.set_xticks(range(k), variables, rotation=30 if max(map(len, variables)) > 8 else 0, ha="right" if max(map(len, variables)) > 8 else "center")
    ax.set_yticks(range(k), variables)
    ax.set_xlabel(c.get("xlabel", ""))
    ax.set_ylabel(c.get("ylabel", ""))
    for spine in ax.spines.values():
        spine.set_visible(False)
    annot = c.get("annot", True)
    cells = []
    for i in range(k):
        for j in range(k):
            r = matrix[i][j]
            patch=mpl.patches.Rectangle((j-.5,i-.5),1,1,facecolor=heat_color(r,cmap),
                                        edgecolor='none',linewidth=0,antialiased=False)
            patch.set_gid(f"heat-{i}-{j}")
            ax.add_patch(patch)
            txt = f"{r:.3f}"
            if annot:
                color,_ = heat_ink(r,cmap)
                t = ax.text(j, i, txt, ha="center", va="center", fontsize=8.5, color=color)
                t.set_gid(f"data-cell-{i}-{j}")
            cells.append(dict(row=variables[i], col=variables[j], r=round(r, 6), n=counts[i][j]))
    caption = (f"{method.capitalize()} correlation matrix of {k} variables "
               f"({', '.join(variables)}); pairwise complete observations per cell. "
               + "; ".join(f"{variables[i]}-{variables[j]} n={counts[i][j]}" for i in range(k) for j in range(i + 1, k)) + ".")
    if omissions(records):
        caption += f" Unavailable input cells: {len(omissions(records))}. Check row-level exclusions in marks.json."
    if profile:
        caption += f" Source {profile['source']}. Input {profile['n']} records."
    marks = dict(kind="heatmap", series=[], variables=variables, method=method, matrix=matrix,
                 contrast=heat_contrast(matrix,annot,cmap),omissions=omissions(records),
                 n_matrix=counts, cells=cells, limits=[-1.0, 1.0], cmap=cmap,
                 source_indices=[r["index"] for r in records], ids=[r["id"] for r in records],
                 source_pairs={f"{variables[i]}|{variables[j]}": used[variables[i], variables[j]] for i in range(k) for j in range(k)})
    write_source_data(out / "source_data.csv", rows, range(1, len(rows) + 1), plot_fields(c, profile["fields"]))
    _export(fig, ax, c, out, dpi, width, height, font, marks, caption, profile)
    return marks


def verify_simple(actual, pts, c):
    if actual.get("palette") != check_palette([s["color"] for s in actual["series"]]):
        raise ValueError("palette audit mismatch")
    names = [s["group"] for s in actual["series"]]
    if names != c.get("order", sorted({p["group"] for p in pts})):
        raise ValueError("groups")
    used = []
    for j, s in enumerate(actual["series"]):
        sel = [p for p in pts if p["group"] == s["group"]]
        ys = [p["y"] for p in sel]
        if s["source_indices"] != [p["index"] for p in sel] or s["ids"] != [p["id"] for p in sel]:
            raise ValueError("wrong mark identity")
        if len(sel) != s["summary"]["n"]:
            raise ValueError("group size")
        lo, med, hi = q3(ys)
        exp = dict(n=len(ys), mean=mean(ys), sd=stdev(ys) if len(ys) > 1 else None, median=med, q1=lo, q3=hi)
        for k, v in exp.items():
            got = s["summary"][k]
            if got != v and (v is None or got is None or not math.isclose(got, v, rel_tol=1e-11, abs_tol=1e-12)):
                raise ValueError("summary mismatch: " + k)
        if actual["kind"] == "bar":
            stat = c.get("stat","mean")
            error = c.get("error","sd" if stat=="mean" else "none")
            if (s.get("stat"),s.get("error"),actual.get("stat"),actual.get("error")) != (stat,error,stat,error):
                raise ValueError("bar settings mismatch")
            if stat!="mean" and error!="none" or error=="none" and s.get("error_half") is not None:
                raise ValueError("invalid bar error for statistic")
            if s.get("x")!=[j] or s.get("y")!=[s.get("value")]:
                raise ValueError("bar coordinate mismatch")
            want = mean(ys) if stat == "mean" else median(ys) if stat == "median" else math.fsum(ys) if stat == "sum" else float(len(ys))
            if not math.isclose(s["value"], want, rel_tol=1e-11, abs_tol=1e-12):
                raise ValueError("bar statistic mismatch")
            if s["error"] != "none":
                sd = stdev(ys)
                half = sd if s["error"] == "sd" else sd / math.sqrt(len(ys)) if s["error"] == "se" else _t975(len(ys) - 1) * sd / math.sqrt(len(ys))
                if not math.isclose(s["error_half"], half, rel_tol=1e-10, abs_tol=1e-12):
                    raise ValueError("bar error mismatch")
        if actual["kind"] == "box":
            iqr = hi - lo
            lo_f, hi_f = lo - 1.5 * iqr, hi + 1.5 * iqr
            inside = [y for y in ys if lo_f <= y <= hi_f]
            if s["fences"] != [lo_f, hi_f]:
                raise ValueError("box fences")
            if s["whiskers"] != [min(inside), max(inside)]:
                raise ValueError("box whiskers")
            outl = [p["index"] for p in sel if not (lo_f <= p["y"] <= hi_f)]
            if s["outliers"] != outl:
                raise ValueError("box outliers")
        if actual["kind"] == "hist":
            if s["density"] != bool(c.get("density", False)):
                raise ValueError("hist density")
            binsp = c.get("bins", "auto")
            edges = np.histogram_bin_edges([p["y"] for p in pts], bins=binsp)
            counts, _ = np.histogram(ys, bins=edges, density=s["density"])
            if s["edges"] != [float(x) for x in edges] or not np.allclose(s["counts"], counts, rtol=1e-12, atol=1e-12):
                raise ValueError("hist bins")
        used.extend(s["source_indices"])
    if sorted(used) != [p["index"] for p in pts]:
        raise ValueError("source coverage")


def review_svg(path, marks):
    from xml.etree import ElementTree as ET
    SVG = "{http://www.w3.org/2000/svg}"
    root = ET.parse(path).getroot()
    if root.tag != SVG + "svg":
        raise ValueError("SVG geometry: document")
    by_id = {}
    for e in root.iter():
        i = e.get("id")
        if i:
            if i in by_id:
                raise ValueError("SVG geometry: ambiguous id " + i)
            by_id[i] = e
    texts = [e.get("id") for e in root.iter(SVG + "text") if e.get("id")]
    def paint(node):
        return " ".join((n.get("style", "") + " " + n.get("fill", "")) for n in node.iter()).lower()
    kind = marks["kind"]
    for j, s in enumerate(marks["series"]):
        color = s["color"].lower()
        if kind == "bar":
            error_node = by_id.get(f"error-bar-{j}")
            if (error_node is None) != (s.get("error_half") is None):
                raise ValueError("SVG geometry: error interval missing or unexpected")
            if error_node is not None:
                path_node=error_node.find(SVG+"path")
                window=by_id["plot-window"].find(SVG+"path")
                def nums(el):
                    if el is None: raise ValueError("SVG geometry: missing path")
                    return list(map(float,re.findall(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?",el.get("d",""))))
                bounds=nums(window)
                line=nums(path_node)
                if len(bounds)<8 or len(line)!=4 or error_node.get("transform") or path_node.get("transform"):
                    raise ValueError("SVG geometry: error interval shape")
                ymin,ymax=marks["ylim"]
                xmin,xmax=marks["xlim"]
                x=min(bounds[::2])+(j-xmin)/(xmax-xmin)*(max(bounds[::2])-min(bounds[::2]))
                top,bottom=min(bounds[1::2]),max(bounds[1::2])
                for (u,v),yval in zip((line[:2],line[2:]),(s["value"]-s["error_half"],s["value"]+s["error_half"])):
                    expected=bottom-(yval-ymin)/(ymax-ymin)*(bottom-top)
                    if not (math.isfinite(u) and math.isfinite(v) and abs(x-u)<.01 and abs(v-expected)<.01):
                        raise ValueError("SVG geometry: bar error endpoints")
            nodes = [by_id.get(f"data-bar-{j}-{k}") for k in range(len(s["x"]))]
            if any(n is None for n in nodes):
                raise ValueError("SVG geometry: missing bar")
            if any(color not in paint(n) for n in nodes):
                raise ValueError("SVG geometry: bar color")
        elif kind == "box":
            if by_id.get(f"data-box-{j}") is None or by_id.get(f"median-{j}") is None:
                raise ValueError("SVG geometry: missing box or median")
            if color not in paint(by_id[f"data-box-{j}"]):
                raise ValueError("SVG geometry: box color")
        elif kind == "hist":
            if by_id.get(f"data-series-{j}") is None or by_id.get(f"data-series-{j}-fill") is None:
                raise ValueError("SVG geometry: missing histogram step")
        if kind in ("bar", "box"):
            label = s["group"]
            tick=by_id.get(f"xtick_{j+1}")
            lines=[] if tick is None else ["".join(t.itertext()) for t in tick.iter(SVG+"text")]
            expected=f"{label} (n={s['summary']['n']})"
            if " ".join(lines).split()!=expected.split():
                raise ValueError("SVG geometry: wrong group position or sample count " + label)
    for key in ("plot-window",):
        if key not in by_id:
            raise ValueError("SVG geometry: missing " + key)


def verify_heatmap(src, out, config, c, manifest, marks):
    from xml.etree import ElementTree as ET
    rows, meta = read(src, c)
    if any(manifest.get(k) != v for k, v in meta.items()):
        raise ValueError("source drift")
    if "source_data.csv" not in manifest["files"]:
        raise ValueError("incomplete manifest")
    check_source_data(out / "source_data.csv", rows, range(1, len(rows) + 1), plot_fields(c, meta["fields"]))
    if c.get("mirror"):
        compare = reconcile(rows, c, config.parent if config else src.parent)
        if "comparison.json" not in manifest["files"] or not compare["match"] or compare != json.loads((out / "comparison.json").read_text(encoding="utf8")):
            raise ValueError("mirror drift")
    variables, matrix, counts, used, method, records = parse_matrix(rows, c)
    annot=c.get("annot",True)
    if (manifest.get("kept"),manifest.get("excluded"))!=(len(rows),0) or len(rows)!=c.get("expected_rows",len(rows)):
        raise ValueError("heatmap input size")
    cmap=c.get("cmap","cividis")
    if marks.get("omissions")!=omissions(records): raise ValueError("heatmap omission ledger mismatch")
    if marks.get("kind")!="heatmap" or marks.get("series")!=[] or marks.get("limits")!=[-1,1] or marks.get("cmap")!=cmap:
        raise ValueError("heatmap scale or kind")
    if marks.get("variables") != variables or marks.get("method") != method or marks.get("n_matrix") != counts:
        raise ValueError("heatmap structure mismatch")
    for i in range(len(variables)):
        for j in range(len(variables)):
            a, b = matrix[i][j], marks["matrix"][i][j]
            if a is None or b is None or not math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError("heatmap r mismatch")
    dim=len(variables)
    pairs={a+"|"+b:used[a,b] for a in variables for b in variables}
    if (marks.get("source_pairs")!=pairs or marks.get("ids")!=[row["id"] for row in records]
        or marks.get("source_indices")!=[row["index"] for row in records]):
        raise ValueError("heatmap pair lineage mismatch")
    expected=[dict(row=a,col=b,n=counts[i][j],r=round(matrix[i][j],6))
              for i,a in enumerate(variables) for j,b in enumerate(variables)]
    if marks.get("cells")!=expected or marks.get("contrast")!=heat_contrast(matrix,annot,cmap):
        raise ValueError("heatmap cell count, correlation or contrast mismatch")
    root = ET.parse(out / "figure.svg").getroot()
    SVG = "{http://www.w3.org/2000/svg}"
    if root.tag != SVG + "svg":
        raise ValueError("SVG geometry: document")
    text_nodes = ["".join(t.itertext()) for t in root.iter(SVG + "text")]
    for v in variables:
        if text_nodes.count(v)<2:
            raise ValueError("SVG geometry: missing variable label " + v)
    ids=[e.get("id") for e in root.iter() if e.get("id")]
    nodes={e.get("id"):e for e in root.iter() if e.get("id")}
    if len(nodes)!=len(ids) or "plot-window" not in nodes:
        raise ValueError("SVG geometry: id collision or missing window")
    window=nodes["plot-window"].find(SVG+"path")
    if window is None: raise ValueError("SVG geometry: missing heatmap patch")
    box=list(map(float,re.findall(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?",window.get("d",""))))
    left,right=min(box[::2]),max(box[::2])
    top,bottom=min(box[1::2]),max(box[1::2])
    from heatcheck import verify as check_colors
    check_colors(out,root,nodes,(left,top,right,bottom),marks,
                 [[heat_color(value,cmap) for value in row] for row in matrix])
    if sum(x.startswith("data-cell-") for x in ids)!=(dim*dim if annot else 0):
        raise ValueError("SVG geometry: annotation count")
    if annot:
        for i in range(dim):
            for j in range(dim):
                g=nodes.get(f"data-cell-{i}-{j}")
                texts=[] if g is None else list(g.iter(SVG+"text"))
                if len(texts)!=1 or g.get("transform"):
                    raise ValueError("SVG geometry: missing or moved cell annotation")
                t=texts[0]
                value=matrix[i][j]
                style=dict(z.strip().split(":",1) for z in t.get("style","").split(";") if ":" in z)
                fill=style.get("fill",t.get("fill","#000000")).strip().lower()
                if "".join(t.itertext())!=f"{value:.3f}" or fill!=heat_ink(value,cmap)[0]:
                    raise ValueError("SVG geometry: annotation text or color")
                x,y=float(t.get("x","nan")),float(t.get("y","nan"))
                if (not abs(x-left-(j+.5)*(right-left)/dim)<.1 or
                    not abs(y-top-(i+.5)*(bottom-top)/dim)<min(5.,(bottom-top)/(2*dim)) or
                    not re.fullmatch(r"(?:rotate\(-?0(?:\.0+)?(?:[, ]+[+\-0-9.eE]+[, ]+[+\-0-9.eE]+)?\))?",t.get("transform",""))):
                    raise ValueError("SVG geometry: annotation position")
    print("PASS heatmap", len(records), "records", len(variables), "variables")
