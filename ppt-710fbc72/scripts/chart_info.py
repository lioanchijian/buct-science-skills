"""Preserve units and numeric display separately from stored data."""
from pptx.oxml.ns import qn
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_LEGEND_POSITION, XL_LABEL_POSITION, XL_MARKER_STYLE, XL_CHART_TYPE
from pptx.oxml.xmlchemy import OxmlElement
from math import isfinite
from pptx.dml.color import RGBColor
import re

LABEL_FLAGS = ("show_category_name","show_series_name","show_value","show_legend_key","show_percentage")


def chart_node(c):
    return c._chartSpace.find(qn("c:chart"))


def blank_mode(c):
    node = chart_node(c).find(qn("c:dispBlanksAs"))
    return "gap" if node is None else node.get("val","gap")


def read_flag(node,default):
    if node is None: return default
    val=node.get("val","1")
    if val not in ("0","1","true","false","on","off"):
        raise ValueError("Invalid chart flag")
    return val in ("1","true","on")


def line_specs(c):
    """Order is the native series order. Do not create styles while reading them."""
    # A missing series-level switch can inherit the enclosing line plot's
    # explicit setting. The library's series getter alone would return True.
    return [dict(smooth=read_flag(s._element.find(qn("c:smooth")),
                                 read_flag(s._element.getparent().find(qn("c:smooth")),bool(s.smooth))),
                 marker=s.marker.style.name if s.marker.style is not None else None,
                 size=s.marker.size) for s in c.series]


def set_display(c,spec):
    linear = c.chart_type in (XL_CHART_TYPE.LINE,XL_CHART_TYPE.LINE_MARKERS)
    if "blanks" in spec:
        mode=spec["blanks"]
        if mode not in ("zero","gap","span") or (mode=="span" and not linear):
            raise ValueError("Use gap or zero, or span on a line chart")
        root=chart_node(c)
        node=root.find(qn("c:dispBlanksAs"))
        if node is None:
            node=OxmlElement("c:dispBlanksAs")
            # The element precedes showDLblsOverMax and extLst in CT_Chart.
            where=next((i for i,n in enumerate(root)
                        if n.tag in (qn("c:showDLblsOverMax"),qn("c:extLst"))),len(root))
            root.insert(where,node)
        node.set("val",mode)
    if "plot_markers" in spec:
        val=spec["plot_markers"]
        if not linear or (val is not None and type(val) is not bool):
            raise ValueError("plot_markers requires a Boolean or an inherited line setting")
        plot=c.plots[0]._element
        node=plot.find(qn("c:marker"))
        if val is None:
            if node is not None: plot.remove(node)
        else:
            if node is None:
                node=OxmlElement("c:marker")
                where=next((i for i,n in enumerate(plot)
                            if n.tag in (qn("c:smooth"),qn("c:axId"),qn("c:extLst"))),len(plot))
                plot.insert(where,node)
            node.set("val","1" if val else "0")
    if "line_display" not in spec:
        return
    rows=spec["line_display"]
    if not linear or not isinstance(rows,list) or len(rows)!=len(c.series):
        raise ValueError("line_display must contain one setting per line")
    for s,opts in zip(c.series,rows):
        if not isinstance(opts,dict) or set(opts)-{"smooth","marker","size"}:
            raise ValueError("Unexpected line display option")
        if "smooth" in opts:
            if type(opts["smooth"]) is not bool: raise ValueError("smooth must be Boolean")
            s.smooth=opts["smooth"]
        choice=opts.get("marker")
        if choice is not None:
            if not isinstance(choice,str) or choice not in XL_MARKER_STYLE.__members__ or choice=="PICTURE":
                raise ValueError("Unsupported marker. Use a verified replacement.")
            s.marker.style=XL_MARKER_STYLE[choice]
        elif "marker" in opts and s.marker.style is not None:
            s.marker.style=None
        size=opts.get("size")
        if size is not None:
            if type(size) is not int or not 2<=size<=72: raise ValueError("Marker size must be 2–72 pt")
            s.marker.size=size


def label_spec(plot):
    """Read plot-wide labels without creating defaults in the source XML."""
    el=plot._element
    if any(n.find(qn("c:dLbls")) is not None for n in el.findall(qn("c:ser"))):
        return {"manual":"series labels"}
    if not plot.has_data_labels:
        return None
    labels=plot.data_labels
    if any(n.tag in (qn("c:dLbl"),qn("c:separator"),qn("c:delete"),qn("c:extLst"))
           for n in labels._element):
        return {"manual":"point labels, separators or extensions"}
    result={k:bool(getattr(labels,k)) for k in LABEL_FLAGS}
    return dict(result,number_format=labels.number_format,
                number_format_is_linked=bool(labels.number_format_is_linked),
                position=int(labels.position) if labels.position is not None else None)


def set_labels(plot, spec):
    if spec is None:
        if plot.has_data_labels: plot.has_data_labels=False
        return
    if (not isinstance(spec,dict) or set(spec)-set(LABEL_FLAGS)-{"number_format","number_format_is_linked","position"}
            or any(type(spec[k]) is not bool for k in (*LABEL_FLAGS,"number_format_is_linked") if k in spec)):
        raise ValueError("Map custom chart labels explicitly, or use standard plot-level data_labels")
    plot.has_data_labels=True
    labels=plot.data_labels
    for k in LABEL_FLAGS:
        setattr(labels,k,spec.get(k,False))
    if "number_format" in spec: labels.number_format=spec["number_format"]
    if "number_format_is_linked" in spec: labels.number_format_is_linked=spec["number_format_is_linked"]
    if spec.get("position") is not None:
        pos=spec["position"]
        labels.position=XL_LABEL_POSITION(pos) if type(pos) is int else getattr(XL_LABEL_POSITION,pos)


def series_format(s):
    el=s._element.find(".//"+qn("c:val")+"/" + qn("c:numRef")+"/"+qn("c:numCache")+"/"+qn("c:formatCode"))
    return el.text if el is not None and el.text else "General"


def point_colors(chart):
    """Keep explicit RGB overrides tied to both the category and the series.
    Return a manual-review record for richer content, without changing it."""
    rows=[]
    manual={'manual':'Review individual point formatting or provide a verified replacement'}
    if not any(n.tag==qn('c:dPt') for n in chart._chartSpace.iter()):return rows
    if len(chart.plots)!=1 or chart.chart_type not in (XL_CHART_TYPE.BAR_CLUSTERED,XL_CHART_TYPE.COLUMN_CLUSTERED):
        return manual
    labels=[str(v.label) for v in chart.plots[0].categories]
    seen=set()
    for j,s in enumerate(chart.series):
        for point in s._element.findall(qn('c:dPt')):
            if list(n.tag for n in point)!=[qn('c:idx'),qn('c:spPr')]:return manual
            idx,style=point
            if len(style)!=1 or style[0].tag!=qn('a:solidFill') or len(style[0])!=1:return manual
            col=style[0][0]
            if (col.tag!=qn('a:srgbClr') or len(col) or style.attrib or style[0].attrib or
                not re.fullmatch('[0-9A-Fa-f]{6}',col.get('val',''))):return manual
            if not idx.get('val','').isdigit():return manual
            i=int(idx.get('val'))
            if (j,i) in seen or i>=len(labels) or i>=len(s.values) or s.values[i] is None:return manual
            seen.add((j,i))
            rows.append(dict(series=s.name,index=i,category=labels[i],rgb=col.get('val').upper()))
    if len(rows)!=sum(1 for n in chart._chartSpace.iter() if n.tag==qn('c:dPt')):return manual
    return rows


def apply_points(chart,spec):
    rows=spec['point_colors']
    if not isinstance(rows,list):raise ValueError('Review custom point styling')
    series={s.name:s for s in chart.series}
    for r in rows:
        i=r['index']
        if (type(i) is not int or not 0<=i<len(spec['categories']) or
                str(spec['categories'][i])!=r['category'] or r['series'] not in series or
                spec['series'][r['series']][i] is None):
            raise ValueError('Point color no longer matches category and series')
        paint=series[r['series']].points[i].format.fill
        paint.solid()
        paint.fore_color.rgb=RGBColor.from_string(r['rgb'])
    if point_colors(chart)!=rows:raise ValueError('Point color mapping mismatch')


def describe_chart(c):
    # Read the actual axes, cached values, category names and titles. Never
    # create a missing title just by reading the title accessor.
    d=dict(kind=str(c.chart_type), blanks=blank_mode(c), point_colors=point_colors(c),title=c.chart_title.text_frame.text if c.has_title else None,
           legend=c.has_legend,
           series=[dict(name=s.name,values=list(s.values),number_format=series_format(s)) for s in c.series])
    if c.chart_type in (XL_CHART_TYPE.COLUMN_CLUSTERED,XL_CHART_TYPE.BAR_CLUSTERED):
        d['invert_negative']=[dict(series=s.name,invert=s.invert_if_negative) for s in c.series]
    if c.chart_type in (XL_CHART_TYPE.LINE,XL_CHART_TYPE.LINE_MARKERS):
        d["plot_markers"]=read_flag(c.plots[0]._element.find(qn("c:marker")),None)
        d["line_display"]=line_specs(c)
    if c.has_legend:
        pos=c.legend._element.find(qn("c:legendPos"))
        d["legend_position_mode"]="absent" if pos is None else ("implicit" if pos.get("val") is None else "explicit")
        d["legend_position"]=int(c.legend.position)
        # The python-pptx accessor resolves omitted overlay to True.
        # PowerPoint lays out an omitted overlay differently from an explicit 1.
        overlay=c.legend._element.find(qn("c:overlay"))
        d["legend_overlay_mode"]="absent" if overlay is None else ("implicit" if overlay.get("val") is None else "explicit")
        d["legend_inside"]=c.legend.include_in_layout
    if len(c.plots)==1 and hasattr(c.plots[0],"categories"):
        d["data_labels"]=label_spec(c.plots[0])
        for attr in ("gap_width","overlap"):
            if hasattr(c.plots[0],attr): d[attr]=getattr(c.plots[0],attr)
        cats=c.plots[0].categories
        if cats.depth<=1:
            d["categories"]=[t.label for t in cats]
        else:
            d["category_paths"]=[list(x) for x in cats.flattened_labels]
    try:
        val=c.value_axis
        cat=c.category_axis
    except (ValueError,AttributeError):
        return d
    d.update(x_title=cat.axis_title.text_frame.text if cat.has_title else None,
             unit=val.axis_title.text_frame.text if val.has_title else None,
             tick_format=val.tick_labels.number_format,
             tick_format_linked=(None if val._element.find(qn("c:numFmt")) is None
                                 else val.tick_labels.number_format_is_linked),
             scale=dict(minimum_scale=val.minimum_scale,maximum_scale=val.maximum_scale,
                        major_unit=val.major_unit,minor_unit=val.minor_unit),
             reverse_x=cat.reverse_order, reverse_y=val.reverse_order)
    return d


def data_for(spec,previous=()):
    cats=spec["categories"]
    if not cats or not spec["series"]:
        raise ValueError("Missing chart data")
    original={r["name"]:r["number_format"] for r in previous}
    data=CategoryChartData()
    data.categories=cats
    formats=spec.get("formats",{})
    if not set(formats)<=set(spec["series"]):
        raise ValueError("Unknown series format")
    for j,(k,v) in enumerate(spec["series"].items()):
        if len(v)!=len(cats) or any(x is not None and
                (type(x) not in (int,float) or not isfinite(x)) for x in v):
            raise ValueError("Invalid value or category count")
        if k not in original and previous and k not in formats and any(x!="General" for x in original.values()):
            raise ValueError("Specify formats for renamed series with custom units")
        data.add_series(k,v,number_format=formats.get(k,original.get(k,"General")))
    return data


def apply_format(chart,spec):
    set_display(chart,spec)
    if 'invert_negative' in spec:
        items=spec['invert_negative']
        if (chart.chart_type not in (XL_CHART_TYPE.COLUMN_CLUSTERED,XL_CHART_TYPE.BAR_CLUSTERED) or
            [e['series'] for e in items]!=[s.name for s in chart.series] or
            any(type(e['invert']) is not bool for e in items)):
            raise ValueError('Check series order and negative-value settings')
        for series,e in zip(chart.series,items):series.invert_if_negative=e['invert']
    if spec.get('point_colors'):apply_points(chart,spec)
    if "data_labels" in spec:
        set_labels(chart.plots[0],spec["data_labels"])
    for attr in ("gap_width","overlap"):
        if attr in spec:
            if not hasattr(chart.plots[0],attr):
                raise ValueError("Unsupported chart property: "+attr)
            setattr(chart.plots[0],attr,spec[attr])
    chart.has_legend=spec.get("legend",True)
    if chart.has_legend:
        if spec.get("legend_position") is not None:
            # python-pptx elides an explicit RIGHT as a default. Office can
            # lay out an empty legendPos at the bottom instead.
            position=XL_LEGEND_POSITION(spec["legend_position"])
            mode=spec.get("legend_position_mode","explicit")
            legend=chart.legend._element
            node=legend.get_or_add_legendPos()
            if mode=="explicit":
                node.set("val",XL_LEGEND_POSITION.to_xml(position))
            elif mode=="implicit": node.attrib.pop("val",None)
            elif mode=="absent": legend.remove(node)
            else: raise ValueError("Unknown legend position mode")
        if spec.get("legend_inside") is not None:
            mode=spec.get("legend_overlay_mode","explicit")
            legend=chart.legend._element
            if mode=="absent":
                node=legend.find(qn("c:overlay"))
                if node is not None:legend.remove(node)
            elif mode in ("implicit","explicit"):
                node=legend.get_or_add_overlay()
                if mode=="implicit":node.attrib.pop("val",None)
                else:node.set("val","1" if spec["legend_inside"] else "0")
            else:raise ValueError("Unknown legend overlay mode")
    if spec.get("title"):
        chart.has_title=True
        chart.chart_title.text_frame.text=spec["title"]
    if spec.get("x_title"):
        chart.category_axis.has_title=True
        chart.category_axis.axis_title.text_frame.text=spec["x_title"]
    chart.value_axis.has_title=True
    chart.value_axis.axis_title.text_frame.text=spec["unit"]
    if "tick_format_linked" in spec and spec["tick_format_linked"] is None:
        axis=chart.value_axis._element
        fmt=axis.find(qn("c:numFmt"))
        if fmt is not None: axis.remove(fmt)
    elif spec.get("tick_format"):
        chart.value_axis.tick_labels.number_format=spec["tick_format"]
        if "tick_format_linked" in spec:
            linked=spec["tick_format_linked"]
            if type(linked) is not bool: raise ValueError("Invalid source link for tick format")
            chart.value_axis.tick_labels.number_format_is_linked=linked
    for k in ("minimum_scale","maximum_scale","major_unit","minor_unit"):
        v=spec.get("scale",{}).get(k)
        if v is not None:
            setattr(chart.value_axis,k,v)
    if spec.get("reverse_x"): chart.category_axis.reverse_order=True
    if spec.get("reverse_y"): chart.value_axis.reverse_order=True


def compare_native(spec,actual):
    """Identify any semantic change in the chart after saving and reopening."""
    if 'invert_negative' in spec and spec['invert_negative']!=actual.get('invert_negative'):
        raise ValueError('Negative-value inversion changed')
    if spec.get('point_colors',[])!=actual.get('point_colors',[]):
        raise ValueError('Chart point colors changed')
    if "kind" in spec:
        desired=str(getattr(XL_CHART_TYPE,spec["kind"],spec["kind"]))
        if actual.get("kind")!=desired: raise ValueError("Chart type changed")
    if "blanks" in spec and spec["blanks"]!=actual.get("blanks"):
        raise ValueError("Chart missing-value display changed")
    if "line_display" in spec:
        saved=actual.get("line_display",[])
        if len(saved)!=len(spec["line_display"]): raise ValueError("Line count changed")
        for i,(expected,row) in enumerate(zip(spec["line_display"],saved),1):
            if any(row.get(k)!=v for k,v in expected.items()):
                raise ValueError("Line display changed for series "+str(i))
    if "data_labels" in spec:
        target=spec["data_labels"]
        actual_labels=actual.get("data_labels")
        if (target is None)!=(actual_labels is None):
            raise ValueError("Chart data label visibility changed")
        for k,v in (target or {}).items():
            if k=="position" and isinstance(v,str): v=int(getattr(XL_LABEL_POSITION,v))
            if actual_labels.get(k)!=v:
                raise ValueError("Chart data label mismatch: "+k)
    if (spec.get("legend_position") is not None and
        spec.get("legend_position_mode","explicit")!=actual.get("legend_position_mode")):
        raise ValueError("Chart legend position declaration changed")
    for key in ("title","unit","x_title","tick_format","tick_format_linked","legend","legend_position","legend_inside","legend_overlay_mode",
                "reverse_x","reverse_y","gap_width","overlap","plot_markers"):
        if key in spec and spec[key]!=actual.get(key):
            raise ValueError("Chart readback changed "+key)
    if list(map(str,spec["categories"]))!=list(map(str,actual.get("categories",[]))):
        raise ValueError("Chart category readback mismatch")
    if len(actual["series"])!=len(spec["series"]):
        raise ValueError("Chart series count mismatch")
    for r,(name,vals) in zip(actual["series"],spec["series"].items()):
        if r["name"]!=name or r["values"]!=vals:
            raise ValueError("Chart data mismatch: "+name)
        if name in spec.get("formats",{}) and spec["formats"][name]!=r["number_format"]:
            raise ValueError("Chart number format mismatch: "+name)
    for key,val in spec.get("scale",{}).items():
        if actual["scale"].get(key)!=val:
            raise ValueError("Chart scale mismatch: "+key)
