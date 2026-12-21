"""Preserve units and numeric display separately from stored data."""
from pptx.oxml.ns import qn
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_LEGEND_POSITION, XL_LABEL_POSITION
from math import isfinite

LABEL_FLAGS = ("show_category_name","show_series_name","show_value","show_legend_key","show_percentage")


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


def describe_chart(c):
    # Read the actual axes, cached values, category names and titles. Never
    # create a missing title just by reading the title accessor.
    d=dict(kind=str(c.chart_type), title=c.chart_title.text_frame.text if c.has_title else None,
           legend=c.has_legend,
           series=[dict(name=s.name,values=list(s.values),number_format=series_format(s)) for s in c.series])
    if c.has_legend:
        d["legend_position"]=int(c.legend.position)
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
            chart.legend.position=XL_LEGEND_POSITION(spec["legend_position"])
        if spec.get("legend_inside") is not None:
            chart.legend.include_in_layout=spec["legend_inside"]
    if spec.get("title"):
        chart.has_title=True
        chart.chart_title.text_frame.text=spec["title"]
    if spec.get("x_title"):
        chart.category_axis.has_title=True
        chart.category_axis.axis_title.text_frame.text=spec["x_title"]
    chart.value_axis.has_title=True
    chart.value_axis.axis_title.text_frame.text=spec["unit"]
    if spec.get("tick_format"):
        chart.value_axis.tick_labels.number_format=spec["tick_format"]
    for k in ("minimum_scale","maximum_scale","major_unit","minor_unit"):
        v=spec.get("scale",{}).get(k)
        if v is not None:
            setattr(chart.value_axis,k,v)
    if spec.get("reverse_x"): chart.category_axis.reverse_order=True
    if spec.get("reverse_y"): chart.value_axis.reverse_order=True


def compare_native(spec,actual):
    """Identify any semantic change in the chart after saving and reopening."""
    if "data_labels" in spec:
        target=spec["data_labels"]
        actual_labels=actual.get("data_labels")
        if (target is None)!=(actual_labels is None):
            raise ValueError("Chart data label visibility changed")
        for k,v in (target or {}).items():
            if k=="position" and isinstance(v,str): v=int(getattr(XL_LABEL_POSITION,v))
            if actual_labels.get(k)!=v:
                raise ValueError("Chart data label mismatch: "+k)
    for key in ("title","unit","x_title","tick_format","legend","legend_position","legend_inside",
                "reverse_x","reverse_y","gap_width","overlap"):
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
