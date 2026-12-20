"""Preserve units and numeric display separately from stored data."""
from pptx.oxml.ns import qn
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_LEGEND_POSITION
from math import isfinite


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
    for key in ("title","unit","x_title","tick_format","legend","reverse_x","reverse_y"):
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
