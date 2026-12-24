"""Synthetic native-file round trips. Check display semantics separately from values."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B check_lines.py')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
import tempfile
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree
import collections.abc
from pptx import Presentation
from pptx.util import Pt
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.oxml.ns import qn
from chart_info import apply_format, compare_native, data_for, describe_chart, chart_node


def check_workbook(path,spec):
    """Read the embedded worksheet independently of the chart value cache."""
    with ZipFile(path) as deck:
        book,=[n for n in deck.namelist() if n.endswith(".xlsx")]
        with ZipFile(BytesIO(deck.read(book))) as xlsx:
            sheet=ElementTree.fromstring(xlsx.read("xl/worksheets/sheet1.xml"))
    cells={c.get("r"):c for c in sheet.iterfind(".//{*}c")}
    for col,values in zip(("B","C"),spec["series"].values()):
        for i,value in enumerate(values,2):
            cell=cells.get(col+str(i))
            raw=cell.findtext("{*}v") if cell is not None else None
            assert cell is None or cell.get("t","n")=="n"
            assert (float(raw) if raw is not None else None)==value


def make(path,spec):
    doc=Presentation()
    slide=doc.slides.add_slide(doc.slide_layouts[6])
    frame=slide.shapes.add_chart(getattr(XL_CHART_TYPE,spec["kind"]),Pt(30),Pt(40),Pt(620),Pt(390),data_for(spec))
    apply_format(frame.chart,spec)
    doc.save(path)
    check_workbook(path,spec)
    return Presentation(path).slides[0].shapes[0]


def bad(spec,view,why):
    try:
        compare_native(spec,view)
    except ValueError as e:
        assert why in str(e),str(e)
    else:
        raise AssertionError("missed "+why)


def run(root):
    spec=dict(kind="LINE_MARKERS",categories=["A","B","C","D"],
              series={"Observed":[1,None,0,4],"Reference":[0,1,2,3]},unit="Time (ms)",
              legend_position=int(XL_LEGEND_POSITION.RIGHT),
              line_display=[dict(smooth=True,marker="DIAMOND",size=8),
                            dict(smooth=False,marker="CIRCLE",size=6)])
    for mode in ("gap","span","zero"):
        source=dict(spec,blanks=mode)
        frame=make(root/(mode+".pptx"),source)
        compare_native(source,describe_chart(frame.chart))
        assert frame.chart.series[0].values==(1,None,0,4)
        assert chart_node(frame.chart).find(qn("c:dispBlanksAs")).get("val")==mode
        if Path(__file__).with_name('migrate.py').exists():
            from migrate import native_chart
            target=make(root/("second-"+mode+".pptx"),native_chart(frame))
            compare_native(source,describe_chart(target.chart))
        if Path(__file__).with_name('edit.py').exists():
            from edit import patch_slide,view
            deck=Presentation(root/(mode+".pptx"))
            slide=deck.slides[0]
            obj=slide.shapes[0]
            values=dict(source["series"],Observed=[2,None,0,4])
            change=dict(categories=source["categories"],series=values)
            op=dict(id=obj.shape_id,op="chart",why="Synthetic correction",before=view(obj),after=change)
            swapped=dict(change,series=dict(reversed(list(values.items()))))
            try:
                patch_slide(slide,dict(op,after=swapped))
            except ValueError as e:
                assert "series order" in str(e)
            else:
                raise AssertionError("Style transfer across reordered series")
            assert view(obj)==op["before"]
            patch_slide(slide,op)
            changed=root/("edited-"+mode+".pptx")
            deck.save(changed)
            check_workbook(changed,change)
            compare_native(dict(source,series=values),describe_chart(Presentation(changed).slides[0].shapes[0].chart))
            print("PASS guarded edit and reopen",mode)
        if mode=="span":
            ch=frame.chart
            pos=ch.legend._element.find(qn("c:legendPos"))
            assert pos.get("val")=="r"
            del pos.attrib["val"]
            bad(source,describe_chart(ch),"legend position declaration")
            pos.set("val","r")
            el=chart_node(ch).find(qn("c:dispBlanksAs"))
            el.set("val","gap")
            bad(source,describe_chart(ch),"missing-value")
            el.set("val","span")
            ch.series[0].smooth=False
            bad(source,describe_chart(ch),"Line display")
            ch.series[0].smooth=True
            ch.series[0].marker.size=9
            bad(source,describe_chart(ch),"Line display")
            other=make(root/"bar.pptx",dict(kind="COLUMN_CLUSTERED",categories=spec["categories"],
                                            series=spec["series"],unit=spec["unit"]))
            bad(source,describe_chart(other.chart),"type changed")
    # A deck can set smoothing on the whole plot. One line overrides it.
    source=dict(spec,kind="LINE",blanks="gap",plot_markers=False,
                line_display=[dict(marker="NONE",smooth=False),dict(marker=None,smooth=True)])
    frame=make(root/"plain.pptx",source)
    ch=frame.chart
    series=ch.series[0]._element
    series.remove(series.find(qn("c:smooth")))
    ch.plots[0]._element.find(qn("c:smooth")).set("val","0")
    frame.part.package.presentation_part.presentation.save(root/"inherit.pptx")
    frame=Presentation(root/"inherit.pptx").slides[0].shapes[0]
    compare_native(source,describe_chart(frame.chart))
    if Path(__file__).with_name('migrate.py').exists():
        target=make(root/"second-inherit.pptx",native_chart(frame))
        compare_native(source,describe_chart(target.chart))
    ch=frame.chart
    ch.plots[0]._element.find(qn("c:marker")).set("val","1")
    bad(source,describe_chart(ch),"plot_markers")
    linked=dict(spec,tick_format="0.00",tick_format_linked=True)
    frame=make(root/"linked.pptx",linked)
    compare_native(linked,describe_chart(frame.chart))
    frame.chart.value_axis.tick_labels.number_format_is_linked=False
    bad(linked,describe_chart(frame.chart),"tick_format_linked")
    print("PASS native gap/span/zero, missing vs zero, inherited and explicit smoothing, markers, legend position, format links, seven negative controls")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp: run(Path(tmp))
