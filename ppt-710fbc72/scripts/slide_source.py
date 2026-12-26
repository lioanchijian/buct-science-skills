"""Cite an exact field from a supplied native slide. Never treat a chart image as raw data."""
from pptx import Presentation
from pptx.oxml.ns import qn
from native_table import grid_info
from claim_check import inherited_unit,header_unit
from chart_data import check_chart


def require(ok,message):
    if not ok:raise ValueError(message)


def read_native(spec,path,cache,describe):
    pg=spec.get('page')
    loc=spec['loc'].strip()
    ids=spec.get('object_path')
    quote=spec.get('quote')
    require(type(pg)==int and pg>=1 and loc in ('slide '+str(pg),'第'+str(pg)+'页'),
            'Supply a physical page and matching slide N locator')
    require(isinstance(ids,list) and ids and all(type(i)==int and i>0 for i in ids),
            'Supply the exact PPTX object_path from scan')
    require(isinstance(quote,str) and quote.strip(),'Quote a native value or text')
    if path not in cache:cache[path]=Presentation(path)
    doc=cache[path]
    require(pg<=len(doc.slides),'PPTX source page outside presentation')
    obj=doc.slides[pg-1]
    for i in ids:
        found=[s for s in getattr(obj,'shapes',()) if s.shape_id==i]
        require(len(found)==1,'Unknown or ambiguous PPTX object')
        obj=found[0]
    group=unit=''
    is_point='series' in spec or 'point' in spec
    if obj.has_table:
        cell=spec.get('cell')
        require(not is_point and isinstance(cell,list) and len(cell)==2 and
                all(type(k)==int and 0<=k<n for k,n in zip(cell,(len(obj.table.rows),len(obj.table.columns)))),
                'Supply only the zero-based row and column of a table cell')
        i,j=cell
        native=obj.table.cell(i,j)
        require(not native.is_spanned,'Reference the merge origin')
        raw=native.text
        key=(path,pg,tuple(ids))
        if key not in cache:
            cache[key]=([[c.text for c in row.cells] for row in obj.table.rows],grid_info(obj.table))
        rows,grid=cache[key]
        group=rows[i][0] if j else ''
        unit=inherited_unit({'table_grid':grid},rows,i,j)
        kind='pptx_cell'
    elif obj.has_chart:
        i,j=spec.get('series'),spec.get('point')
        require('cell' not in spec and type(i)==type(j)==int and min(i,j)>=0,
                'Supply only a zero-based series and point')
        key=(path,pg,tuple(ids))
        if key not in cache:
            check_chart(obj.chart_part)
            cache[key]=describe(obj.chart)
        meta=cache[key]
        require(len(obj.chart.plots)==1 and i<len(meta['series']) and j<len(meta.get('categories',[])),
                'Check the source plot, category, series and point')
        fmt=meta['series'][i].get('number_format') or ''
        require('%' not in fmt and '%' not in (meta.get('tick_format') or '') and
                obj.chart._element.find('.//'+qn('c:dispUnits')) is None,
                'Use the supplied methods or data table for scaled and percentage values')
        series=list(obj.chart._element.iter(qn('c:ser')))[i]
        points=series.findall('/'.join(qn('c:'+s) for s in ('val','numRef','numCache','pt')))
        literals=[pt.findtext(qn('c:v')) for pt in points if int(pt.get('idx'))==j]
        require(len(literals)==1 and literals[0],'Missing or ambiguous numeric point')
        raw=literals[0]
        group=str(meta['categories'][j])
        unit=header_unit(meta.get('unit'))
        spec['evidence_series']=meta['series'][i]['name']
        kind='pptx_point'
    else:
        require(obj.has_text_frame and not is_point and 'cell' not in spec,'Not a native text source')
        raw=obj.text_frame.text
        require(raw.count(quote)==1,'Text must occur exactly once in the cited object')
        kind='pptx_text'
    if kind!='pptx_text':require(raw==quote,'Quote the entire original cell or raw chart value')
    if group:spec['evidence_group']=group
    if unit:spec['evidence_unit']=unit
    return raw,kind
