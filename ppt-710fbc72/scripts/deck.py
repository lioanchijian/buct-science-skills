"""Editable talk compiler, v1.0. Run with -B. See references/plan.md."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
import argparse, collections.abc, hashlib, json, math, re, shutil, subprocess, tempfile
import time, zipfile, unicodedata
import os
from pathlib import Path
import pptx
from pptx import Presentation
from pptx.util import Pt
from pptx.oxml.xmlchemy import OxmlElement
from pptx.oxml.ns import qn
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from lxml import etree as ET
from chart_info import describe_chart, data_for, apply_format, compare_native
from claim_check import attach as attach_numbers
from native_table import grid_info, validate_grid, arrange, verify_grid
import notation

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write(path, obj):
    Path(path).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def norm(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC',str(s))).casefold()

def text_of(s):
    if s.has_table:
        return '\n'.join(' | '.join(c.text for c in r.cells) for r in s.table.rows)
    return s.text if s.has_text_frame else ''

def box(s):
    return [round(k/12700,2) if k is not None else None for k in (s.left,s.top,s.width,s.height)]

def inventory(s):
    d=dict(id=s.shape_id,name=s.name,pt=box(s),text=text_of(s))
    if s.has_table:
        d['table_grid']=grid_info(s.table)
        d['table_cells']=[[cell.text for cell in row.cells] for row in s.table.rows]
    if s._element.tag==qn('p:pic'):
        nv=s._element.find('.//'+qn('p:cNvPr'))
        d['alt']=nv.get('descr','') if nv is not None else ''
        if s._element.find('.//'+qn('a:blip')+'[@'+qn('r:embed')+']') is not None:
            d['image_sha256']=hashlib.sha256(s.image.blob).hexdigest()
    if s.is_placeholder:
        d.update(idx=s.placeholder_format.idx,kind=str(s.placeholder_format.type))
    if s.has_chart:
        d['chart']=str(s.chart.chart_type)
        d['chart_content']=describe_chart(s.chart)
    if hasattr(s,'shapes'):
        d['group']=[inventory(c) for c in s.shapes]
    return d

def layouts(p):
    return [x for m in p.slide_masters for x in m.slide_layouts]

def notes(sl):
    if sl.has_notes_slide:
        t=sl.notes_slide.notes_text_frame
        return t.text if t else ''
    return ''

def slideinfo(sl):
    return dict(layout=str(sl.slide_layout.part.partname),
                master=str(sl.slide_layout.slide_master.part.partname),
                shapes=[inventory(s) for s in sl.shapes],notes=notes(sl))

def inspect(path, dest):
    p=Presentation(path)
    data=dict(sha256=digest(path),canvas_pt=[p.slide_width.pt,p.slide_height.pt],
        layouts=[dict(layout=i,name=l.name,part=str(l.part.partname),
                      master=str(l.slide_master.part.partname),slots=[inventory(s) for s in l.shapes])
                 for i,l in enumerate(layouts(p))],
        pages=[slideinfo(sl) for sl in p.slides])
    write(dest,data)
    print(len(data['layouts']),'layouts,',len(p.slides),'pages ->',dest)

def paper_box(pg):
    # PDF text and image boxes are unrotated, whereas page.rect and raster clips are visual.
    return pg.rect*pg.derotation_matrix


def paper(path,dest):
    from pdf_api import fitz
    with fitz.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError('Encrypted PDF. Request authorized readable copy.')
        write(dest,[dict(page=i+1,rect=list(paper_box(pg)),rotation=pg.rotation,display_rect=list(pg.rect),
            text=pg.get_text(sort=True),
            image_boxes=[list(m['bbox']) for m in pg.get_image_info()],
            captions=[list(b[:5]) for b in pg.get_text('blocks') if re.search(
                r'(fig\.?|figure|table|图|表|式)\s*[A-Z]?\d',b[4],re.I)]) for i,pg in enumerate(pdf)])
        print(len(pdf),'PDF pages ->',dest)

def crop(path,page,rect,dest):
    from pdf_api import fitz
    with fitz.open(path) as pdf:
        if not 1<=page<=len(pdf):
            raise ValueError('Bad PDF page')
        pg=pdf[page-1]
        clip=fitz.Rect(rect)
        if clip.is_empty or not paper_box(pg).contains(clip):
            raise ValueError('Crop outside page')
        pg.get_pixmap(matrix=fitz.Matrix(3,3),clip=clip*pg.rotation_matrix,alpha=False).save(str(dest))

def reset(p):
    ids=p.slides._sldIdLst
    for item in list(ids):
        p.part.drop_rel(item.rId)
        ids.remove(item)

def fill(tf,value,pt=None):
    tf.clear()
    for i,line in enumerate(str(value).split('\n')):
        a=tf.add_paragraph() if i else tf.paragraphs[0]
        a.text=line
        if pt:
            a.font.size=Pt(float(pt))

def region(slot,rel):
    x,y,w,h=[float(k) for k in rel]
    if min(x,y)<0 or min(w,h)<=0 or x+w>1.00001 or y+h>1.00001:
        raise ValueError('Use fractional box inside slot')
    return (int(slot.left+x*slot.width),int(slot.top+y*slot.height),
            int(w*slot.width),int(h*slot.height))

def put_image(sl,src,rect,name):
    x,y,w,h=rect
    pic=sl.shapes.add_picture(str(src),x,y)
    ratio=min(w/pic.width,h/pic.height)
    pic.width,pic.height=int(pic.width*ratio),int(pic.height*ratio)
    pic.left,pic.top=x+(w-pic.width)//2,y+(h-pic.height)//2
    pic.name=name
    node=pic._element.find('.//'+qn('p:cNvPr'))
    if node is not None: node.set('descr',name)
    return pic

def bind(slot,shape):
    """Bind a full content object to its layout slot."""
    import copy
    e=slot._element
    ph=e.find('.//'+qn('p:ph'))
    nv=shape._element.find('.//'+qn('p:nvPr'))
    nv.append(copy.deepcopy(ph))
    e.getparent().remove(e)

from retain import transfer,graph_hash

def insert(sl,b,slot,rect):
    if 'native' in b:
        obj=transfer(sl,b['native'],rect)
        if slot is not None and 'box' not in b:bind(slot,obj)
        return obj
    if 'text' in b:
        if slot is not None and 'box' not in b:
            obj=slot
        else:
            obj=sl.shapes.add_textbox(*rect)
            obj.text_frame.word_wrap=True
        if b.get('notation'):
            notation.restore(obj.text_frame,b['notation'],b['text'],b.get('pt'))
        else:fill(obj.text_frame,b['text'],b.get('pt'))
        return obj
    if 'image' in b:
        if not b.get('caption'):
            raise ValueError('Supply figure number, units and caption')
        obj=put_image(sl,b['image'],rect,b['caption'])
    elif 'table' in b:
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        rows=b['table']
        validate_grid(rows,b.get('merges',[]))
        obj=sl.shapes.add_table(len(rows),len(rows[0]),*rect)
        numeric={j for j in range(len(rows[0])) if len(rows)>1 and
                 all(re.fullmatch(r'[\s+\-−0-9.,%‰Ee±]+',str(r[j])) for r in rows[1:])}
        for i,row in enumerate(rows):
            for j,v in enumerate(row):
                cell=obj.table.cell(i,j)
                fill(cell.text_frame,str(v) if v is not None else '',b.get('pt'))
                cell.vertical_anchor=MSO_ANCHOR.MIDDLE
                if j in numeric:
                    for para in cell.text_frame.paragraphs: para.alignment=PP_ALIGN.RIGHT
        arrange(obj.table,b,rect)
        for cell in b.get('cell_notation',[]):
            i,j=cell['cell']
            target=obj.table.cell(i,j)
            if target.is_spanned: raise ValueError('Hidden notation in merged cell')
            notation.restore(target.text_frame,cell['notation'],target.text,b.get('pt'))
        notation.check_alignment(obj.table,b.get('source_alignment',[]),apply=True)
    elif 'chart' in b:
        from pptx.enum.chart import XL_CHART_TYPE
        c=b['chart']
        data=data_for(c)
        obj=sl.shapes.add_chart(getattr(XL_CHART_TYPE,c['kind']),*rect,data)
        apply_format(obj.chart,c)
    else:
        raise ValueError('Unknown object')
    if slot is not None and 'box' not in b:
        bind(slot,obj)
    return obj

def footers(sl,values,number,issues):
    from copy import deepcopy
    kinds={PH.FOOTER:'footer',PH.DATE:'date',PH.SLIDE_NUMBER:'number'}
    requested={key for key in kinds.values() if values.get(key)}
    for slot in sl.slide_layout.placeholders:
        key=kinds.get(slot.placeholder_format.type)
        if key not in requested:
            continue
        elem=deepcopy(slot._element)
        if any(a.startswith('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}')
               for n in elem.iter() for a in n.attrib):
            issues.append('Check linked field: '+key)
            continue
        elem.find('.//'+qn('p:cNvPr')).set('id',str(sl.shapes._next_shape_id))
        sl.shapes._spTree.insert_element_before(elem,'p:extLst')
        target=sl.placeholders[slot.placeholder_format.idx]
        field=elem.find('.//'+qn('a:fld'))
        if key=='number' and field is not None and field.get('type')=='slidenum':
            t=field.find(qn('a:t'))
            if t is None:
                t=ET.SubElement(field,qn('a:t'))
            t.text=str(number)
        else:
            fill(target.text_frame,str(number) if key=='number' else values[key])
        if 'ink' in values:
            # Limit the override to this slide's requested footer placeholders.
            from pptx.dml.color import RGBColor
            from pptx.text.text import Font
            color=values['ink']
            if not isinstance(color,str) or not re.fullmatch('#[0-9a-fA-F]{6}',color) or not str(values.get('ink_reason') or '').strip():
                raise ValueError('Provide fields.ink as #RRGGBB and document fields.ink_reason')
            for n in elem.iter():
                if n.tag not in (qn('a:r'),qn('a:fld')):continue
                props=n.find(qn('a:rPr'))
                if props is None:
                    props=OxmlElement('a:rPr')
                    n.insert(0,props)
                Font(props).color.rgb=RGBColor.from_string(color[1:].upper())
        requested.remove(key)
    for key in sorted(requested):
        issues.append('No usable layout placeholder: '+key)

def make(p,page,issues,checks=None):
    if checks is None:checks=[]
    if type(page.get('layout')) is not int or not 0<=page['layout']<len(layouts(p)):
        raise ValueError('Unknown layout index')
    if type(page.get('seconds')) not in (int,float) or not page['seconds']>0:
        raise ValueError('Supply a positive time allocation per slide')
    sl=p.slides.add_slide(layouts(p)[page['layout']])
    slots={s.placeholder_format.idx:s for s in sl.placeholders}
    title=sl.shapes.title
    if title is not None:
        if page.get('title_notation'):
            notation.restore(title.text_frame,page['title_notation'],page['title'],page.get('title_pt'))
            checks.append((title.shape_id,None,page['title_notation']))
        else:fill(title.text_frame,page['title'],page.get('title_pt'))
    elif not any(b.get('text')==page['title'] for b in page['blocks']):
        raise ValueError('No title slot. Place title explicitly in blocks.')
    used=set()
    transferred=[]
    for b in page['blocks']:
        slot=None
        if 'slot' in b:
            k=b['slot']
            slot=slots[k]
            if title is not None and title.shape_id==slot.shape_id:
                raise ValueError('Title slot reserved')
            if k in used or ('box' not in b and any(bb is not b and bb.get('slot')==k for bb in page['blocks'])):
                raise ValueError('Repeated slot needs box on each block')
            rect=region(slot,b.get('box',[0,0,1,1]))
            if 'box' not in b:
                used.add(k)
        else:
            if not b.get('reason'):
                raise ValueError('Absolute placement requires reason')
            rect=tuple(Pt(float(k)) for k in b['abs_pt'])
            issues.append('Free placement: '+b['reason'])
        obj=insert(sl,b,slot,rect)
        # Only a single inset chart can own its original layout placeholder.
        # Shared slots remain unbound and still require independent review.
        if (slot is not None and 'box' in b and b.get('native',{}).get('chart_digest')
                and obj.has_chart and sum(1 for blk in page['blocks'] if blk.get('slot')==k)==1):
            bind(slot,obj)
            used.add(k)
        if 'native' in b:transferred.append((b['native'],obj))
        if b.get('notation'):checks.append((obj.shape_id,None,b['notation']))
        for cell in b.get('cell_notation',[]):
            checks.append((obj.shape_id,cell['cell'],cell['notation']))
    ids={(source['page'],source['id']):ob.shape_id for source,ob in transferred}
    for source,ob in transferred:
        for name in ('a:stCxn','a:endCxn'):
            for endpoint in ob._element.iter(qn(name)):
                dest=ids.get((source['page'],int(endpoint.get('id'))))
                if dest is None:raise ValueError('Unmapped connector endpoint')
                endpoint.set('id',str(dest))
    for k,slot in slots.items():
        if k not in used and not (title is not None and title.shape_id==slot.shape_id):
            e=slot._element
            e.getparent().remove(e)
    if page.get('fields'):
        footers(sl,page['fields'],len(p.slides),issues)
    return sl

from evidence import located,match_glyphs

def sources(page,issues):
    rows=[]
    native={}
    fingerprints={}
    if not page['sources']:
        raise ValueError('Every page requires evidence')
    for original in page['sources']:
        src={k:v for k,v in original.items() if not k.startswith('evidence_') and k not in ('quote_check','location_check')}
        if not all(isinstance(src.get(k),str) and src[k].strip() for k in ('file','loc','supports')):
            raise ValueError('Supply file, loc and supports for every source')
        f=Path(src['file'])
        if not f.is_file():
            issues.append('Missing source '+str(f))
            rows.append(src)
            continue
        status='manual'
        raw=None
        location='manual'
        if f.suffix.lower()=='.pdf':
            from pdf_api import fitz
            with fitz.open(f) as doc:
                if type(src.get('page')) is not int or not (1<=src['page']<=len(doc)):
                    raise ValueError('Bad PDF page for '+src['loc'])
                pg=doc[src['page']-1]
                location='page_in_bounds'
                if 'rect' in src:
                    clip=fitz.Rect(src['rect'])
                    if clip.is_empty or not paper_box(pg).contains(clip):
                        raise ValueError('Source rectangle outside page')
                    location='rectangle_in_bounds'
                if src.get('quote'): raw=pg.get_text(clip=clip if 'rect' in src else None)
        elif f.suffix.lower()=='.pptx' and 'object_path' in src:
            from slide_source import read_native
            raw,location=read_native(src,f,native,describe_chart)
        elif src.get('quote') and f.suffix.lower() in ['.csv','.txt','.md','.json','.tsv']:
            raw,location=located(src,f)
        if raw is None:
            status='unverified'
            issues.append('Unverified source location or quotation '+src['loc'])
        if raw is not None:
            quote=norm(src['quote'])
            check=(r'(?<!\d[.,])(?<![\d+\-−])' if quote and quote[0].isdigit() else '')+re.escape(quote)
            if quote and quote[-1].isdigit(): check+=r'(?!\d|[.,]\d)'
            status='matched' if quote and re.search(check,norm(raw)) else 'check_quote'
            if status=='matched' and re.search(r'\d',src['quote']):
                from glyph_regions import normalized as exact
                if exact(src['quote']) not in exact(raw):status='check_quote'
            if location=='page_in_bounds' and status=='matched':
                if norm(raw).count(quote)!=1:status='unverified'
                else:location='unique_on_page'
            if status!='matched': issues.append('Verify extract at '+src['loc'])
        if f not in fingerprints:fingerprints[f]=digest(f)
        fingerprint=fingerprints[f]
        if src.get('sha256') and src['sha256']!=fingerprint:
            raise ValueError('Source revision differs: '+src['loc'])
        rows.append(dict(src,sha256=fingerprint,quote_check=status,location_check=location))
    return rows

def annotate(sl,page,rows):
    txt=page['notes'].strip()
    if not txt or not page.get('claim'):
        raise ValueError('Missing claim or talk track')
    refs=list(dict.fromkeys(Path(s['file']).name+' · '+s['loc'] for s in rows))
    body='\n'.join(line for line in txt.splitlines() if line.strip() not in refs).strip()
    if not body: raise ValueError('Talk track contains only references')
    # During a 1:1 migration an inherited transcript is not an editable citation list.
    # Row citations still travel in the page map and source audit.
    if page.get('_inherited_notes') is True:
        sl.notes_slide.notes_text_frame.text=page['notes']
        return
    sl.notes_slide.notes_text_frame.text=body+'\n\n'+'\n'.join(refs)

def text_capacity(s):
    if not s.has_text_frame or not s.text_frame.text.strip():
        return None
    w,h=s.width.pt,s.height.pt
    if h<=0:
        return None
    sizes=[int(n.get('sz'))/100 for n in s._element.iter()
           if n.tag in (qn('a:rPr'),qn('a:defRPr')) and n.get('sz')]
    size=sizes[0] if sizes else 18.0
    per=max(1.0,w-14.4)/size
    lines=0
    for para in s.text_frame.paragraphs:
        text=para.text
        if not text.strip():
            lines+=1
            continue
        em=sum(1.0 if ord(ch)>0x2E7F else 0.55 for ch in text)
        lines+=max(1,math.ceil(em/per))
    need=lines*size*1.2+7.2
    return round(need/h,3)

def geometry(sl,p):
    alerts=[]
    used=[]
    for s in sl.shapes:
        rect=box(s)
        if None in rect:
            alerts.append([s.shape_id,'unresolved geometry'])
            continue
        x,y,w,h=rect
        if min(x,y)<-1 or x+w>p.slide_width.pt+1 or y+h>p.slide_height.pt+1 or min(w,h)<=0:
            alerts.append([s.shape_id,'outside canvas'])
        ratio=text_capacity(s)
        if ratio is not None and ratio>1.08:
            alerts.append([s.shape_id,'text overflow risk',ratio])
        for j,a,b,c,d in used:
            area=max(0,min(x+w,a+c)-max(x,a))*max(0,min(y+h,b+d)-max(y,b))
            if area>.03*min(w*h,c*d) and area>1:
                alerts.append([s.shape_id,j,'check overlap',round(area,2)])
        used.append((s.shape_id,x,y,w,h))
    return alerts

def style_hashes(path):
    with zipfile.ZipFile(path) as z:
        return {k:hashlib.sha256(ET.tostring(ET.fromstring(z.read(k)),method='c14n')).hexdigest()
                for k in z.namelist() if re.fullmatch(r'ppt/(slideMasters|slideLayouts|theme)/[^/]+\.xml',k)}

def render(src,folder,p):
    if os.environ.get('SLIDE_RENDERER')=='powerpoint':
        # Optional desktop path for a trusted, locally produced presentation.
        # Close only the read-only file opened here, never the user's application.
        if os.name!='nt': raise ValueError('PowerPoint export requires Windows')
        from runtime_budget import export_ppt
        path=folder/'talk.pdf'
        version=export_ppt(src,path)
        return inspect_export(path,folder,p,version)
    from runtime_budget import remaining,record
    office=shutil.which('soffice') or shutil.which('libreoffice')
    if not office:
        return dict(state='unavailable',reason='LibreOffice missing')
    from pdf_api import fitz
    with tempfile.TemporaryDirectory() as tmp:
        version=subprocess.check_output([office,'--version'],timeout=remaining(15,4),text=True).strip()
        cmd=[office,'-env:UserInstallation='+(Path(tmp)/'profile').as_uri(),'--headless',
             '--convert-to','pdf','--outdir',tmp,str(src.resolve())]
        run=subprocess.run(cmd,capture_output=True,timeout=remaining(100,4),text=True)
        export=Path(tmp)/(src.stem+'.pdf')
        if run.returncode or not export.exists():
            raise RuntimeError((run.stdout+run.stderr)[-500:])
        path=folder/'talk.pdf'
        shutil.copyfile(export,path)
        import equation_print
        corners=equation_print.select(read(folder/'plan.json'),p) if (folder/'plan.json').is_file() else {}
        positions=equation_print.export(office,tmp,src,folder,corners) if corners else None
    result=inspect_export(path,folder,p,version)
    if positions:result['print_layout']=positions
    return result




def leaves(shapes):
    for item in shapes:
        if hasattr(item,'shapes'):
            yield from leaves(item.shapes)
        else:
            yield item


def light(rgb):
    c=[v/255 for v in rgb]
    x=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in c]
    return .2126*x[0]+.7152*x[1]+.0722*x[2]


def solid_rectangle(item,rect):
    """PDF writers use either re or a closed path of four connected edges."""
    if item['fill_opacity']!=1:return False
    paths=item['items']
    if len(paths)==1:return paths[0][0]=='re' and paths[0][1].contains(rect)
    if len(paths)!=4 or any(p[0]!='l' for p in paths):return False
    if any(p[2]!=paths[(i+1)%4][1] for i,p in enumerate(paths)):return False
    r=item['rect']
    if not r.contains(rect):return False
    if any(a.x!=b.x and a.y!=b.y for _,a,b in paths):return False
    return {tuple(path[1]) for path in paths}=={tuple(p) for p in (r.tl,r.tr,r.bl,r.br)}


def vector_backdrop(page,rect,bg,fg,samples,cache):
    """Prove uniform fill or one thin, opaque neutral line *behind* black text."""
    if page.rotation or fg==bg:return None
    try:
        if 'log' not in cache:
            cache['log']=page.get_bboxlog()
            cache['paths']={v['seqno']:v for v in page.get_drawings()}
        ink=fills=0
        rule=None
        for seq,(op,box,*_) in enumerate(cache['log']):
            if not rect.intersects(box):continue
            if op=='fill-text':
                ink+=1
                continue
            if ink or op not in ('fill-path','stroke-path'):return None
            item=cache['paths'][seq]
            if op=='stroke-path':
                from pdf_ink import stroke_clear
                if stroke_clear(item,rect):continue
            if op=='fill-path':
                if rule or not solid_rectangle(item,rect):return None
                if tuple(round(c*255) for c in item['fill'])!=bg:return None
                fills+=1
                continue
            if (rule or not fills or fg!=(0,0,0) or bg!=(255,255,255) or
                item['type']!='s' or item['stroke_opacity']!=1 or not 0<item['width']<=1 or
                len(item['items'])!=1 or item['items'][0][0]!='l'):return None
            _,a,b=item['items'][0]
            if (a.y!=b.y or not rect.y0<=a.y<=rect.y1 or
                    min(a.x,b.x)>rect.x0 or max(a.x,b.x)<rect.x1):return None
            rgb=tuple(round(v*255) for v in item['color'])
            if len(rgb)!=3 or len(set(rgb))!=1:return None
            rule=rgb
        if ink!=1 or not fills:return None
        axis=max(range(3),key=lambda i:abs(fg[i]-bg[i]))
        for color in samples:
            t=(color[axis]-bg[axis])/(fg[axis]-bg[axis])
            if not 0<=t<=1 or any(abs(c-(b+t*(f-b)))>2 for c,b,f in zip(color,bg,fg)):
                return None
        # For neutral black-on-white the line itself, not any antialiased
        # pixel, gives the darkest possible paper and the worst contrast.
        return [bg,rule] if rule else [bg]
    except (AttributeError,IndexError,TypeError,ValueError,KeyError,RuntimeError):
        return None


def column_paper(page,rect,bg,fg,samples,cache):
    """Bound contrast for opaque black type within or at the foot of a text box.

    Require a full white base and exactly one rectangular paint, either fully
    covering the text box or confined to its bottom quarter.
    """
    if page.rotation or fg!=(0,0,0):return None
    white=(255,255,255)
    try:
        from pdf_ink import stroke_clear
        base=False
        ink=0
        paper=None
        for seq,(op,bounds,*_) in enumerate(cache['log']):
            if not rect.intersects(bounds):continue
            if op=='fill-text':
                ink+=1
                continue
            if ink or op not in ('fill-path','stroke-path'):return None
            item=cache['paths'][seq]
            if op=='stroke-path':
                if stroke_clear(item,rect):continue
                return None
            box=item['rect']
            if item['type']!='f' or not solid_rectangle(item,box) or paper:return None
            rgb=tuple(round(v*255) for v in item['fill'])
            if rgb==white and box.contains(rect):
                base=True
                continue
            if not base or len(rgb)!=3 or rgb==white or box.width<rect.height:return None
            full=box.contains(rect)
            if full:
                if max(abs(x-y) for x,y in zip(rgb,bg))>1:return None
            elif (box.y0<rect.y1-rect.height*.25 or box.y1<rect.y1+rect.height
                    or bg!=white):return None
            # Conservative lower bound including quantization of the PDF color.
            paper=tuple(max(0,c-1) for c in rgb)
        if ink!=1 or not paper or samples[bg]<42:return None
        if 'trace' not in cache:cache['trace']=page.get_texttrace()
        text=[rec for rec in cache['trace'] if rect.intersects(rec['bbox'])]
        if not text or any(rec.get('type')!=0 or rec.get('opacity')!=1 or
                           not rec.get('color') or any(rec['color']) for rec in text):return None
        # Every observed color must be compatible with white/black or this
        # fill/black. A second ink, tint or pattern leaves the case for review.
        axis=max(range(3),key=lambda k:paper[k])
        if not paper[axis]:return None
        seen=0
        for color,n in samples.items():
            if max(abs(a-b) for a,b in zip(color,paper))<=2:seen+=n
            if not full and max(color)-min(color)<=2:continue
            t=color[axis]/paper[axis]
            if t>1.02 or any(abs(c-t*p)>3 for c,p in zip(color,paper)):return None
        if seen<6:return None
        return [paper] if full else [white,paper]
    except (AttributeError,IndexError,KeyError,TypeError,ValueError,RuntimeError):
        return None


def review_print(page,bitmap,spans):
    """Contrast is a screening estimate. Never recolor scientific data automatically."""
    from pdf_api import fitz
    from collections import Counter
    result=dict(checked=0,low_contrast=[],mixed_background=[],outside=[],unmeasured=0)
    cache={}
    sx=bitmap.width/page.rect.width
    sy=bitmap.height/page.rect.height
    for s in spans:
        text=s['text'].strip()
        if not text:continue
        rect=fitz.Rect(s['bbox'])*page.rotation_matrix
        info=dict(text=text[:90],box_pt=[round(v,2) for v in rect],size_pt=round(s['size'],2))
        if not (page.rect+(-.75,-.75,.75,.75)).contains(rect):
            result['outside'].append(info)
        rect=rect & page.rect
        if rect.is_empty or not isinstance(s.get('color'),int):
            result['unmeasured']+=1
            continue
        # Sample both the perimeter and interior. Avoid text-heavy areas dominating a single scanline.
        samples=Counter()
        for i in range(12):
            for j in range(7):
                x=int((rect.x0+(i+.5)*rect.width/12)*sx)
                y=int((rect.y0+(j+.5)*rect.height/7)*sy)
                samples[bitmap.pixel(min(x,bitmap.width-1),min(y,bitmap.height-1))[:3]]+=1
        fg=tuple((s['color']>>shift)&255 for shift in (16,8,0))
        threshold=3 if s['size']>=18 or (s.get('flags',0)&16 and s['size']>=14) else 4.5
        # Do not let a bright patch or dense strokes conceal a second, lower-contrast fill.
        bg,n=samples.most_common(1)[0]
        plausible=[color for color,freq in samples.most_common() if freq>=6 and color!=fg]
        if bg==fg:plausible.append(bg)
        proof=None
        ink_evidence=None
        edge=False
        if len(plausible)>1 and n>=42 and s.get('alpha',255)==255:
            proof=vector_backdrop(page,rect,bg,fg,samples,cache)
            if not proof and len(plausible)==2:
                proof=column_paper(page,rect,bg,fg,samples,cache)
                edge=bool(proof)
            if not proof:
                from ink_paper import uniform
                backdrop=uniform(page,s,rect,bg,fg,cache,solid_rectangle)
                if backdrop:
                    lower,source=backdrop
                    proof=[lower]
                    ink_evidence=source
            if proof:plausible=proof
        ratios=[]
        for color in plausible:
            a,b=sorted([light(color),light(fg)])
            ratios.append(((b+.05)/(a+.05),color))
        if ink_evidence is not None:
            # Do not round a borderline ratio up before the independent handoff check.
            result.setdefault('verified_ink_paper',[]).append(dict(
                info,threshold=threshold,worst_ratio=min(ratios)[0],**ink_evidence))
        if edge:
            result.setdefault('verified_edges',[]).append(dict(info,threshold=threshold,
                coverage='solid' if len(proof)==1 else 'lower_edge',
                paper_lower_bound='#%02X%02X%02X'%proof[-1],worst_ratio=round(min(ratios)[0],3)))
        elif proof and len(proof)==2:
            result.setdefault('verified_backdrops',[]).append(dict(info,threshold=threshold,
                rule_rgb='#%02X%02X%02X'%proof[1],worst_ratio=round(min(ratios)[0],3)))
        mixed=(n<42 or (len(plausible)>1 and not proof) or s.get('alpha',255)!=255)
        if mixed:
            result['mixed_background'].append(dict(info,background_samples=n,threshold=threshold,
                sampled_ratios=[round(x[0],3) for x in ratios]))
        if not ratios or s.get('alpha',255)!=255:
            result['unmeasured']+=1
            continue
        ratio,bg=min(ratios)
        result['checked']+=1
        if ratio<threshold:
            result['low_contrast'].append(dict(info,ratio=round(ratio,3),threshold=threshold,
                text_rgb='#%02X%02X%02X'%fg,estimated_background='#%02X%02X%02X'%bg))
    return result


def inspect_export(path,folder,p,version):
    from pdf_api import fitz
    audit=[]
    with fitz.open(path) as doc:
        for i,pg in enumerate(doc):
            name='page-%03d.png'%(i+1)
            bitmap=pg.get_pixmap(matrix=fitz.Matrix(1.75,1.75),colorspace=fitz.csRGB,alpha=False)
            bitmap.save(str(folder/name))
            raw=norm(pg.get_text())
            spans=[s for b in pg.get_text('dict',flags=0)['blocks'] for l in b.get('lines',[]) for s in l['spans']]
            lost,matched=match_glyphs(pg,p,i,text_of,describe_chart,norm) if i<len(p.slides) else ([],[])
            from pdf_ink import audit as inspect_ink
            ink=inspect_ink(pg,matched,solid_rectangle)
            audit.append(dict(png=name,sha256=digest(folder/name),missing_text_candidates=lost,object_checks=matched,
                              unresolved=[m for m in matched if m.get('status')=='review']+ink['review'],
                              unembedded_fonts=ink['unembedded_fonts'],replacement_glyphs=ink['replacement_glyphs'],
                              legibility=review_print(pg,bitmap,spans),fonts=sorted({s['font'] for s in spans}),
                              ink_rgb=sorted({'#%06X'%s['color'] for s in spans if isinstance(s.get('color'),int)}),
                              min_pt=min((round(s['size'],1) for s in spans),default=None),
                              images=len(pg.get_image_info()),page_pt=list(pg.rect)))
    return dict(state='exported' if len(audit)==len(p.slides) else 'page_count_mismatch',
                object_review='review' if len(audit)!=len(p.slides) or any(
                    r['missing_text_candidates'] or r.get('unresolved') or r['legibility']['low_contrast'] or r['legibility']['outside'] for r in audit) else 'matched',
                pdf='talk.pdf',office=version,sha256=digest(path),pages=audit,
                deck_sha256=digest(Path(path).with_suffix('.pptx')) if Path(path).with_suffix('.pptx').is_file() else None)

def build(planfile,output,skip=False):
    start=time.monotonic()
    plan=read(planfile)
    folder=Path(output)
    folder.mkdir(parents=True,exist_ok=True)
    if (folder/'talk.pptx').exists():
        raise ValueError('Use new output folder for each revision')
    template=plan['template']
    template_start=digest(template)
    if plan.get('target_sha256',template_start)!=template_start:
        raise ValueError('Wrong template revision')
    p=Presentation(template)
    reset(p)
    index=[]
    pages=plan['pages']
    if not pages:
        raise ValueError('Empty deck')
    notation_checks=[]
    for i,page in enumerate(pages,1):
        issues=[]
        refs=sources(page,issues)
        notation_checks.append([])
        sl=make(p,page,issues,notation_checks[-1])
        if page.get('center_reason'):
            title=sl.shapes.title
            if title is None:raise ValueError('Need a title slot to center this layout')
            dx=round((p.slide_width-title.width)/2-title.left)
            for shape in sl.shapes:
                if shape.left is None or not (0<=shape.left+dx<=p.slide_width-shape.width):
                    raise ValueError('Authorized alignment would exceed the slide boundary')
                shape.left,shape.top,shape.width,shape.height=shape.left+dx,shape.top,shape.width,shape.height
            page['applied_shift_pt']=dx/12700
        annotate(sl,page,refs)
        index.append(dict(page=i,role=page['role'],claim=page['claim'],sources=refs,
                          seconds=page['seconds'],issues=issues,uncertainty=page.get('uncertainty',[])))
    src=folder/'talk.pptx'
    p.save(src)
    write(folder/'plan.json',plan)
    p=Presentation(src)
    assert len(p.slides)==len(index)
    for i,sl in enumerate(p.slides):
        index[i].update(slideinfo(sl),geometry=geometry(sl,p))
        index[i]['notation_verified']=notation.verify(sl,notation_checks[i])
        planned=[b for b in pages[i]['blocks'] if 'table' in b]
        native=[s.table for s in sl.shapes if s.has_table]
        if len(planned)!=len(native): raise ValueError('Table count after save')
        for spec,table in zip(planned,native):
            verify_grid(table,spec)
            notation.check_alignment(table,spec.get('source_alignment',[]))
        specs=[b['chart'] if 'chart' in b else b['native'] for b in pages[i]['blocks'] if 'chart' in b or b.get('native',{}).get('chart_digest')]
        saved=[s.chart for s in sl.shapes if s.has_chart]
        if len(saved)!=len(specs): raise ValueError('Chart count after save')
        for spec,ch in zip(specs,saved):
            if spec.get('chart_digest'):
                if graph_hash(ch.part)!=spec['chart_digest']:raise ValueError('Native chart or dependency changed')
            else:compare_native(spec,describe_chart(ch))
        if not notes(sl):
            raise ValueError('Notes missing after save')
        if pages[i].get('_inherited_notes') and notes(sl)!=pages[i]['notes']:
            raise ValueError('Original speaker notes changed during migration')
    number_summary=attach_numbers(index)
    write(folder/'pages.json',index)
    flags=[]
    if plan.get('count') is not None and len(index)!=plan['count']:
        flags.append('page count')
    if sum(e['seconds'] for e in index)>plan['budget_s']:
        flags.append('time budget')
    before,after=style_hashes(template),style_hashes(src)
    changed_styles=sorted(k for k in before if before[k]!=after.get(k))
    template_parts=dict(changed=changed_styles,added=sorted(set(after)-set(before)),
                        original_unchanged=not changed_styles)
    if changed_styles:
        flags.append('Template parts changed: see audit.json')
    try:
        proof=dict(state='skipped') if skip else render(src,folder,p)
    except Exception as exc:
        proof=dict(state='failed',reason=str(exc))
    if digest(template)!=template_start: raise ValueError('Template changed while building')
    meta=dict(case_id=plan['case_id'],status='partial',audience=plan['audience'],flags=flags,
              template=template,template_sha256=digest(template),artifact='talk.pptx',
              sha256=digest(src),page_map='pages.json',preview=proof,changes=plan['changes'],
              template_parts=template_parts,number_review=number_summary,
              evidence_sha256={k:digest(folder/k) for k in ('plan.json','pages.json')},
              uncertainty=['Review all pages, scientific claims and output_contract before finalizing'],
              python=sys.version.split()[0],pptx=pptx.__version__,elapsed_s=round(time.monotonic()-start,2))
    write(folder/'audit.json',meta)
    print(len(index),'pages,',proof['state'],'flags',flags,'->',folder)
    return meta

def main():
    a=argparse.ArgumentParser()
    modes=a.add_subparsers(required=True,dest='mode')
    for name in ['inspect','paper','build','crop']:
        q=modes.add_parser(name)
        q.add_argument('src')
        q.add_argument('dest')
        if name=='build':
            q.add_argument('--skip-render',action='store_true')
        if name=='crop':
            q.add_argument('page',type=int)
            q.add_argument('rect',type=float,nargs=4)
    args=a.parse_args()
    if args.mode=='crop':
        crop(args.src,args.page,args.rect,args.dest)
    elif args.mode=='build':
        build(args.src,args.dest,args.skip_render)
    else:
        globals()[args.mode](args.src,args.dest)

if __name__=='__main__':
    main()
