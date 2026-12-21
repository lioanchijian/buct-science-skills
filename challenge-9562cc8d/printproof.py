"""Read the emitted SVG, estimate type size at final placement, and count overplotted observations."""
from collections import defaultdict
from xml.etree import ElementTree as ET
import math
import re
import textwrap


def wrap_if_needed(fig,ax):
    """Only break at spaces. Never truncate labels, change values, or shrink the font."""
    positions=ax.get_xticks()
    original=[t.get_text() for t in ax.get_xticklabels()]
    if len(positions)!=len(original): return
    for length in (None,19,14,10):
        fig.canvas.draw()
        renderer=fig.canvas.get_renderer()
        boxes=[t.get_window_extent(renderer) for t in ax.get_xticklabels()]
        if not any(a.x1+2>b.x0 for a,b in zip(boxes,boxes[1:])): return
        names=[]
        for full in original:
            group,sep,n=full.rpartition('  (n=')
            if not sep: return
            lines=([group] if length is None else
                   textwrap.wrap(group,width=length,break_long_words=False,break_on_hyphens=False))
            names.append('\n'.join(lines+['(n='+n]))
        ax.set_xticks(positions,names)


def proof(svg,c):
    root=ET.parse(svg).getroot()
    width,height=c.get('size_mm',[165,105])
    target=c.get('target_width_mm',width)
    minimum=c.get('min_print_pt',0)
    if (type(target) not in (int,float) or type(minimum) not in (int,float) or
        min(target,width,height)<=0 or minimum<0 or not math.isfinite(target+minimum)):
        raise ValueError('Set a positive target_width_mm and nonnegative min_print_pt')
    for name,expected in [('width',width),('height',height)]:
        v=root.get(name,'')
        if not v.endswith('pt') or not abs(float(v[:-2])*25.4/72-expected)<.03:
            raise ValueError('SVG print size mismatch')
    sizes=[]
    unresolved=0
    for t in root.iter('{http://www.w3.org/2000/svg}text'):
        if not ''.join(t.itertext()).strip(): continue
        match=re.search(r'(?:^|[;\s:])(\d+(?:\.\d+)?)(?:px|pt)\b', t.get('style',''))
        if match: sizes.append(float(match[1]))
        else: unresolved+=1
    if not sizes: raise ValueError('No measurable text in SVG. Check svg.fonttype and math labels.')
    smallest=min(sizes)
    effective=smallest*target/width
    if minimum and (unresolved or effective+1e-6<minimum):
        raise ValueError(f'min_print_pt={minimum:g} at {target:g} mm. Measured minimum {effective:.2f} pt. '
                         'Use a larger placement or rebuild at target width. Recheck unresolved text.')
    return dict(source_width_mm=width,target_width_mm=target,text_nodes=len(sizes),
                unmeasured_nodes=unresolved,min_font_pt=round(smallest,4),effective_min_pt=round(effective,4),
                min_print_pt=minimum,minimum_width_mm=round(minimum*width/smallest,3) if minimum else None)


def overplot(series):
    buckets=defaultdict(list)
    for line in series:
        for i,x,y in zip(line['source_indices'],line['x'],line['y']):
            buckets[x,y].append((i,line['group']))
    groups=[q for q in buckets.values() if len(q)>1]
    return dict(unique_positions=len(buckets),hidden_by_exact_overlap=sum(len(g)-1 for g in groups),
                shared_between_groups=sum(len({row[1] for row in g})>1 for g in groups),
                coincident_rows=sorted(sorted(row[0] for row in g) for g in groups))
