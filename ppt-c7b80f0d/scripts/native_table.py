"""Reconstruct editable grid geometry. Work in original grid coordinates, never visible-cell offsets."""
import math


def text_grid(table):
    return [[c.text for c in row.cells] for row in table.rows]


def rectangles(table):
    return [[r, c, r + cell.span_height - 1, c + cell.span_width - 1]
            for r, row in enumerate(table.rows) for c, cell in enumerate(row.cells)
            if cell.is_merge_origin]


def grid_info(table):
    return dict(merges=rectangles(table),
                row_weights=[int(row.height) for row in table.rows],
                col_weights=[int(col.width) for col in table.columns])


def validate_grid(rows, merges):
    if not isinstance(rows,list) or not rows or not all(isinstance(r,list) and r for r in rows):
        raise ValueError('Provide a non-empty table grid')
    n, m = len(rows), len(rows[0])
    if any(len(row) != m for row in rows):
        raise ValueError('Ragged table')
    if not isinstance(merges,list):
        raise ValueError('Use a list of inclusive zero-based merge rectangles')
    seen = set()
    for rect in merges:
        if not isinstance(rect,list) or len(rect)!=4 or any(type(i) is not int for i in rect):
            raise ValueError('Invalid table merge coordinates')
        top,left,bottom,right = rect
        if not (0<=top<=bottom<n and 0<=left<=right<m and (top,left)!=(bottom,right)):
            raise ValueError('Table merge outside grid or empty')
        for r in range(top,bottom+1):
            for c in range(left,right+1):
                if (r,c) in seen:
                    raise ValueError('Overlapping table merges')
                seen.add((r,c))
                if (r,c)!=(top,left) and rows[r][c] not in ('',None):
                    raise ValueError(f'Hidden value in spanned cell {r},{c}. Resolve before merging.')


def sizes(weights,total,count):
    if (not isinstance(weights,list) or len(weights)!=count or
        any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in weights)):
        raise ValueError('Use one positive finite weight per table row or column')
    scale = total / math.fsum(weights)
    cuts = [0]+[round(math.fsum(weights[:i])*scale) for i in range(1,count)]+[total]
    spans = [end-start for start,end in zip(cuts,cuts[1:])]
    if min(spans)<1:
        raise ValueError('Table dimension rounds to zero')
    return spans


def arrange(table,spec,rect):
    for group,axis,weights,total in ((table.rows,'height','row_weights',rect[3]),
                                    (table.columns,'width','col_weights',rect[2])):
        if weights in spec:
            for part,amount in zip(group,sizes(spec[weights],total,len(group))):
                setattr(part,axis,amount)
    for a,b,c,d in spec.get('merges',[]):
        table.cell(a,b).merge(table.cell(c,d))
    # Explicitly encode the header intended by the generated table. Impress
    # can otherwise lose its emphasis on import. Never style an existing edit.
    header=spec.get('first_row',table.first_row)
    if not isinstance(header,bool):raise ValueError('first_row must be boolean')
    table.first_row=header
    if header:
        for cell in table.rows[0].cells:
            if cell.is_spanned:continue
            for p in cell.text_frame.paragraphs:
                # Inherit at paragraph level. Run emphasis belongs to the source notation.
                p.font.bold=True


def verify_grid(table,spec):
    info=grid_info(table)
    expected=[['' if cell is None else str(cell) for cell in row] for row in spec['table']]
    if text_grid(table)!=expected or info['merges']!=sorted(spec.get('merges',[])):
        raise ValueError('Saved table content or merge map differs from plan')
    for key in ('row_weights','col_weights'):
        if key in spec and sizes(spec[key],sum(info[key]),len(info[key])) != info[key]:
            raise ValueError('Saved table proportions differ from plan')
