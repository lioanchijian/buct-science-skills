"""Validated publication graphics. Use audited linear or log axes; never discard a mark silently."""
import csv, sys, json, warnings, platform
from pathlib import Path
from statistics import median, mean, stdev, quantiles
from math import isclose
import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
from publication import axis_label, choose_font, publish
from PIL import Image
from source import plot_fields, read, save, sha, prepare, by_group, reconcile, write_source_data
import charts
from printproof import proof, overplot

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


def eq(a, b):
    if len(a) != len(b) or not all(
        isclose(float(x), float(y), rel_tol=1e-12, abs_tol=1e-12) for x, y in zip(a, b)
    ):
        raise ValueError("drawn coordinates diverge from input")


def stats(g):
    ys = [p["y"] for p in g]
    lo, _, hi = quantiles(ys, method="inclusive") if len(ys) > 1 else [ys[0]] * 3
    return dict(
        n=len(g),
        mean=mean(ys),
        sd=stdev(ys) if len(g) > 1 else None,
        median=median(ys),
        q1=lo,
        q3=hi,
    )


def prepare_log_ticks(ax,scales):
    # Default minor log labels can be split into math glyphs, or disappear between decades.
    from matplotlib.ticker import FixedLocator, MaxNLocator, NullFormatter
    for k,mode in scales.items():
        if mode!='log':continue
        axis=getattr(ax,k+'axis')
        lo,hi=sorted(axis.get_view_interval())
        locs=[v for v in axis.get_majorticklocs() if lo<=v<=hi]
        if len(locs)<2:
            # Select readable numbers inside this range. The transform remains logarithmic.
            locs=[v for v in MaxNLocator(nbins=4).tick_values(lo,hi) if lo<=v<=hi and v>0]
            if len(locs)<2:raise ValueError('Insufficient distinct log ticks, rescale the measurement unit')
            axis.set_major_locator(FixedLocator(locs))
        axis.set_minor_formatter(NullFormatter())


def axis_evidence(ax):
    # Read the formatter and freeze the chosen major locations before switching backends.
    from matplotlib.ticker import FixedLocator
    result={}
    for name,axis in [('x',ax.xaxis),('y',ax.yaxis)]:
        lo,hi=sorted(axis.get_view_interval())
        locs=[float(v) for v in axis.get_majorticklocs() if lo<=v<=hi]
        axis.set_major_locator(FixedLocator(locs))
        labels=axis.get_major_formatter().format_ticks(locs)
        if not locs or len(labels)!=len(locs) or len(set(labels))!=len(locs) or not all(labels):
            raise ValueError('Axis labels absent or ambiguous, adjust measurement units')
        result[name]=dict(title=axis.get_label_text(),values=locs,labels=list(labels),
                          offset=axis.get_major_formatter().get_offset())
    return result


def render(points, c, out, profile=None):
    kind = c.get("kind", "scatter" if c.get("x") else "interval")
    if kind not in ["scatter", "line", "ecdf", "interval", *charts.SIMPLE]:
        raise ValueError("choose scatter, line, ecdf, interval, bar, box or hist")
    if kind in charts.SIMPLE:
        return charts.render_simple(points, c, out, profile, kind)
    groups = by_group(points, c)
    if len(groups) > len(STYLE):
        raise ValueError("facet more than eight groups")
    dpi = int(c.get("dpi", 320))
    width, height = c.get("size_mm", [165, 105])
    if dpi < 300 or min(width, height) < 45:
        raise ValueError("DPI or size too small")
    font = choose_font(c,[name for name,g in groups])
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
    fig, ax = plt.subplots(figsize=(width / 25.4, height / 25.4), dpi=dpi, constrained_layout=True)
    ax.patch.set_gid("plot-window")
    scales={k:c.get(k+'scale','linear') for k in ('x','y')}
    for k,scale in scales.items():
        if scale=='log':
            getattr(ax,'set_'+k+'scale')('log',base=10)
            axis=getattr(ax,k+'axis')
            # Numeric tick strings remain normal editable SVG text.
            from matplotlib.ticker import FuncFormatter
            axis.set_major_formatter(FuncFormatter(lambda val,_:format(val,'.8g')))
    ax.set_axisbelow(True)
    ax.grid(axis="x" if kind == "interval" else "y", color="#dbe1e5", lw=0.55)
    ax.tick_params(length=3, pad=4)
    if c.get("title"):
        ax.set_title(c["title"], loc="left", pad=12, fontweight="bold", fontsize=11)
    ylab = axis_label(c)
    mappings = []
    for j, (name, g) in enumerate(groups):
        color, marker, ls = STYLE[j]
        label = f"{name}  (n={len(g)})"
        st = stats(g)
        gaps = []
        if kind == "interval":
            pos = len(groups) - 1 - j
            xx = [st["q1"], st["median"], st["q3"]]
            (line,) = ax.plot(xx, [pos] * 3, lw=2.4, color=color, solid_capstyle="round")
            (dot,) = ax.plot(st["median"], pos, marker=marker, color=color, mec="white", ms=8)
            dot.set_gid(f"median-{j}")
            eq(line.get_xdata(), xx)
            eq(dot.get_xdata(), [median([r["y"] for r in g])])
            yy = [pos] * 3
        elif kind == "ecdf":
            g = sorted(g, key=lambda p: p["y"])
            xx = [g[0]["y"]] + [p["y"] for p in g]
            yy = [i / len(g) for i in range(len(g) + 1)]
            (line,) = ax.step(xx, yy, where="post", label=label, lw=1.6, color=color, ls=ls)
            eq(line.get_xdata()[1:], sorted(p["y"] for p in g))
            eq(line.get_ydata(), yy)
        else:
            if kind == "line":
                g = sorted(g, key=lambda p: p["x"])
            xx = [p["x"] for p in g]
            yy = [p["y"] for p in g]
            if kind == "line" and len(set(xx)) != len(xx):
                raise ValueError("ambiguous ties on ordered axis")
            gaps = [i for i,p in enumerate(g) if kind=="line" and p.get("break_before")]
            def segments(v):
                breaks = set(gaps)
                return [t for i,x in enumerate(v) for t in ([float("nan"),x] if i in breaks else [x])]
            (line,) = ax.plot(
                segments(xx),
                segments(yy),
                color=color,
                marker=marker,
                label=label,
                ls=ls if kind == "line" else "none",
                lw=1.2,
                ms=4.6 if len(g) < 200 else 3.1,
                mew=0.65,
                mfc="white",
            )
            eq([x for x in line.get_xdata() if x==x], xx)
            eq([y for y in line.get_ydata() if y==y], yy)
        line.set_gid(f"data-series-{j}")
        mappings.append(
            dict(
                group=name,
                summary=st,
                source_indices=[p["index"] for p in g],
                ids=[p["id"] for p in g],
                x=xx,
                y=yy,
                break_before=gaps,
                color=color,
                marker=marker if kind != "ecdf" else None,
                style=str(ls) if kind in ("ecdf", "line") else None,
            )
        )
    if kind == "interval":
        ax.set_yticks(range(len(groups)), [f"{n}  (n={len(v)})" for n, v in reversed(groups)])
        ax.set_ylim(-0.6, len(groups) - 0.4)
        ax.set_xlabel(ylab)
    else:
        if kind == "ecdf":
            ax.set_xlabel(ylab)
            ax.set_ylabel(c.get("probability_label", "Cumulative fraction"))
            ax.set_ylim(-0.02, 1.02)
        else:
            ax.set_xlabel(c["xlabel"])
            ax.set_ylabel(ylab)
        if c.get("group"):
            ax.legend(
                loc="upper center",
                bbox_to_anchor=(0.5, -0.22),
                frameon=False,
                ncol=min(3 if width>=132 else 2, len(groups)),
            )
    ax.margins(x=0.07)
    prepare_log_ticks(ax,scales)
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Glyph .* missing.*")
        warnings.filterwarnings("error", message=".*constrained_layout.*")
        fig.canvas.draw()
        measured_axes=axis_evidence(ax)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        for axis in [ax.xaxis, ax.yaxis]:
            boxes = [
                t.get_window_extent(renderer)
                for t in axis.get_ticklabels()
                if t.get_visible() and t.get_text()
            ]
            boxes = [b for b in boxes if b.overlaps(ax.bbox.expanded(2, 2))]
            if any(a.overlaps(b) for a, b in zip(boxes, boxes[1:])):
                raise ValueError("overlapping ticks: increase size or reduce ticks")
        extent = fig.get_tightbbox(renderer)
        if (
            min(extent.x0, extent.y0) < -0.001
            or extent.x1 > fig.get_figwidth() + 0.001
            or extent.y1 > fig.get_figheight() + 0.001
        ):
            raise ValueError("labels or legend clipped")
        for fmt, meta in [("png", {}), ("pdf", {"CreationDate": None}), ("svg", {"Date": None})]:
            fig.savefig(out / ("figure." + fmt), dpi=dpi, metadata=meta)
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
    save(
        out / "marks.json",
        dict(
            kind=kind,legend_expected=bool(c.get("group") and kind!="interval"),
            series=mappings,
            print_review=proof(out/"figure.svg",c),
            overplot=overplot(mappings) if kind=="scatter" else None,
            dpi=dpi,
            pixels=pixels,
            size_mm=[width, height],
            font=font,
            axes="linear" if "log" not in scales.values() else scales,
            xlim=list(ax.get_xlim()), ylim=list(ax.get_ylim()),axis_labels=measured_axes,
            palette=charts.check_palette([s["color"] for s in mappings]),
            python=platform.python_version(),
            matplotlib=mpl.__version__,
        ),
    )
    explanation = {
        "interval": "Points mark medians. Lines span Q1 to Q3 by linear interpolation and describe dispersion.",
        "line": "Observed values in ascending order within each group. No smoothing. Breaks in the line = "+
                str(sum(len(s['break_before']) for s in mappings))+".",
        "scatter": "One marker per complete observation. Coincident markers may overlap.",
        "ecdf": "Empirical cumulative fraction at or below the observed value, including ties.",
    }
    caption = (
        f"{ylab}. {explanation[kind]} " + ", ".join(f"{k} (n={len(g)})" for k, g in groups) + "."
    )
    if kind in ("scatter", "line"):
        caption += " Horizontal axis shows " + c["xlabel"] + "."
    if kind=="scatter":
        overlap=overplot(mappings)
        caption += (f" {overlap['unique_positions']} distinct positions. "
                    f"{overlap['hidden_by_exact_overlap']} additional observations share coordinates. "
                    f"{overlap['shared_between_groups']} positions combine different groups.")
    if profile:
        caption += f" Source {profile['source']}. Included {len(points)} of {profile['n']} records, excluded {profile['n']-len(points)}."
    for k,mode in scales.items():
        if mode=='log':caption+=' '+k.upper()+' axis uses a base-10 logarithmic scale.'
    if c.get("rule_ref"):
        caption += " Selection rules follow " + c["rule_ref"].rstrip(".。") + "."
    caption += " Group medians in the displayed response units are "+", ".join(
        f"{s['group']} {s['summary']['median']:.6g}" for s in mappings)+"."
    publish(out,c,profile,json.loads((out/'marks.json').read_text(encoding='utf8')),caption)
    return mappings


def run(src, config, out):
    c = json.loads(config.read_text(encoding="utf-8-sig"))
    from source import validate_axes
    validate_axes(c)
    rows, meta = read(src, c)
    if c.get("expected_rows") is not None and len(rows)!=c["expected_rows"]:
        raise ValueError("unexpected input size")
    out.mkdir(parents=True, exist_ok=False)
    if c.get("mirror"):
        comparison = reconcile(rows,c,config.parent)
        save(out/"comparison.json",comparison)
        if not comparison["match"]:
            raise ValueError("mirror differs, see comparison.json")
    if c.get("kind") == "heatmap":
        save(out / "settings.json", c)
        charts.render_heatmap(rows, c, out, meta, config.parent)
        meta.update(kept=len(rows), excluded=0, files={p.name: sha(p) for p in sorted(out.iterdir())})
        save(out / "manifest.json", meta)
        print(meta["n"], meta["kept"], meta["excluded"], len(c.get("variables", [])), "heatmap variables")
        return
    pts, log = prepare(rows, c)
    save(out / "rows.json", log)
    write_source_data(out / "source_data.csv", rows, [p["index"] for p in pts], plot_fields(c, meta["fields"]))
    save(out / "settings.json", c)
    marks = render(pts, c, out, meta)
    if sorted(i for s in marks for i in s["source_indices"]) != [p["index"] for p in pts]:
        raise ValueError("coverage")
    meta.update(
        kept=len(pts),
        excluded=len(rows) - len(pts),
        files={p.name: sha(p) for p in sorted(out.iterdir())},
    )
    save(out / "manifest.json", meta)
    print(meta["n"], meta["kept"], meta["excluded"], len(marks), "series")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
