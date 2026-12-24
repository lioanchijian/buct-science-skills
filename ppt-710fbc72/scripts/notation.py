"""Keep scientific text semantics while inheriting the target template's typography."""
from pptx.oxml.ns import qn
from pptx.util import Pt


def capture(tf):
    """Plain text stays in the normal field. Retain semantic runs only when needed."""
    paragraphs=[]
    needed=False
    for p in tf.paragraphs:
        chunks=[]
        needed=needed or bool(p.level)
        for node in p._p:
            if node.tag==qn('a:br'):
                chunks.append(dict(br=True))
            if node.tag!=qn('a:r'):continue
            attrs=node.find(qn('a:rPr'))
            data=dict(text=node.findtext(qn('a:t')) or '')
            if attrs is not None:
                for key in ('baseline','b','i'):
                    v=attrs.get(key)
                    if v is not None:
                        if key=='baseline':
                            data[key]=int(v[:-1]) * 1000 if v.endswith('%') else int(v)
                        elif v in ('true','false','1','0'):
                            data[key]=v in ('1','true')
                        else:raise ValueError('Unknown emphasis flag')
                        needed=True
            chunks.append(data)
        paragraphs.append(dict(level=p.level,runs=chunks))
    if needed:
        if flatten(paragraphs)!=tf.text:
            raise ValueError('Scientific text includes a field. Supply an explicit source-checked replacement.')
        return paragraphs


def flatten(rows):
    return '\n'.join(''.join('\v' if x.get('br') else x['text'] for x in p['runs']) for p in rows)


def restore(tf,rows,txt,size):
    if flatten(rows)!=txt:raise ValueError('Stale notation for revised content')
    tf.clear()
    for idx,row in enumerate(rows):
        p=tf.add_paragraph() if idx else tf.paragraphs[0]
        p.level=row['level']
        if size:p.font.size=Pt(float(size))
        for item in row['runs']:
            if item.get('br'):
                p.add_line_break()
                continue
            r=p.add_run()
            r.text=item['text']
            if 'baseline' in item:r._r.get_or_add_rPr().set('baseline',str(item['baseline']))
            if 'b' in item:r.font.bold=item['b']
            if 'i' in item:r.font.italic=item['i']
    if capture(tf)!=rows:raise ValueError('Notation reconstruction failed')


def verify(sl,checks):
    shapes={o.shape_id:o for o in sl.shapes}
    for shape_id,cell,rows in checks:
        obj=shapes[shape_id]
        tf=(obj.table.cell(*cell) if cell else obj).text_frame
        if capture(tf)!=rows or tf.text!=flatten(rows):
            raise ValueError('Scientific text changed on reopen, object '+str(shape_id))
    return len(checks)
