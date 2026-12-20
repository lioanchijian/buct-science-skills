"""Measure finished Matplotlib artwork, independently of its source figure."""
from pathlib import Path
from PIL import Image
import json, math, re
try:
    import pymupdf as fitz
except ImportError:
    import fitz

def tiff(path):
    from io import BytesIO
    with Image.open(BytesIO(path.read_bytes())) as im:
        im.load()
        dpi=im.tag_v2.get(282),im.tag_v2.get(283)
        scale=2.54 if im.tag_v2.get(296)==3 else 1.
        dx,dy=[float(x)*scale for x in dpi]
        return dict(format=im.format,pages=im.n_frames,width=im.width/dx*25.4,height=im.height/dy*25.4,
                    dpi=min(dx,dy),axes=(dx,dy),color={'L':'Grayscale'}.get(im.mode,im.mode),
                    alpha=('A' in im.getbands() or bool(im.tag_v2.get(338))),
                    compression={1:'none',5:'LZW',8:'deflate',32946:'deflate'}.get(im.tag_v2.get(259),'other'))

def pdf(path):
    with fitz.open(stream=path.read_bytes(),filetype='pdf') as doc:
        page=doc[0]
        # Force decoding of the page and its resources.
        page.get_pixmap(matrix=fitz.Matrix(1,1),alpha=False)
        fonts=page.get_fonts(full=True)
        text=page.get_text().strip()
        embedded=bool(fonts and text) and all(f[2] not in ('Type3','Type 3') and
                    f[0]>0 and bool(doc.extract_font(f[0])[-1]) for f in fonts)
        fontmode='TrueType' if embedded and all(f[1] in ('ttf','ttc') for f in fonts) else (
            'embedded' if embedded else 'outline' if not fonts and not text else 'unverified')
        draws=page.get_drawings()
        widths=[float(d['width']) for d in draws if d.get('type') in ('s','fs') and d.get('width') is not None]
        alpha=any(d.get(k) is not None and d[k]<1 for d in draws for k in ('stroke_opacity','fill_opacity'))
        for i in range(1,doc.xref_length()):
            obj=doc.xref_object(i)
            if re.search(r'/SMask\s+(?!/None)\d+\s+\d+\s+R',obj) or any(
                    float(v)<1.0 for v in re.findall(r'/(?:ca|CA)\s+([0-9.]+)',obj)): alpha=True
        dpis=[]
        for info in page.get_image_info():
            a,b,c,d,_,_=info['transform']
            if math.hypot(a,b)>0 and math.hypot(c,d)>0:
                dpis.extend([72*info['width']/math.hypot(a,b),72*info['height']/math.hypot(c,d)])
        return dict(format='PDF' if doc.is_pdf else 'unknown',pages=len(doc),
                    width=page.rect.width*25.4/72,height=page.rect.height*25.4/72,
                    fonts=fontmode,line=min(widths,default=None),alpha=alpha,dpi=min(dpis,default=None))

def eps(path):
    s=path.read_bytes().decode('latin1')
    signature=s.startswith('%!PS-Adobe-') and 'EPSF-' in s[:90] and re.search(r'(?m)^showpage\s*$',s)
    bbox=re.search(r'(?m)^%%HiResBoundingBox:\s+([^\n]+)',s) or re.search(r'(?m)^%%BoundingBox:\s+([^\n]+)',s)
    x,y,u,v=map(float,bbox[1].split())
    body=s.split('%%EndProlog')[-1]
    pages=max(len(re.findall(r'(?m)^%%Page:',s)),len(re.findall(r'(?m)^showpage\s*$',body)))
    types=re.findall(r'/FontType\s+(\d+)',s)
    text=bool(re.search(r'\b(?:glyphshow|show|ashow|xshow)\b',body))
    embed=bool(types and set(types)=={'42'} and '/sfnts' in s and text)
    fontmode='Type 42' if embed else 'outline' if not types and not text and 'selectfont' not in body else 'unverified'
    widths=[float(t) for t in re.findall(r'(?<![\w.])([\d.]+(?:e[+-]?\d+)?)\s+setlinewidth\b',body)]
    alpha=bool(re.search(r'\.set(?:opacity|shape)alpha|/SMask\b|/ImageType\s+3\b',s))
    dpis=[]
    for m in re.finditer(r'([\d.]+)\s+([\d.]+)\s+scale\s+/DataString\s+\d+\s+string def\s+(\d+)\s+(\d+)\s+8\s+\[',body):
        sx,sy,w,h=map(float,m.groups())
        dpis.extend([w*72/sx,h*72/sy])
    if body.count('colorimage')*2!=len(dpis):
        raise ValueError('unrecognized EPS image geometry')
    return dict(format='EPS' if signature else 'unknown',pages=pages,width=(u-x)*25.4/72,height=(v-y)*25.4/72,
                fonts=fontmode,line=min(widths,default=None),alpha=alpha,dpi=min(dpis,default=None))

def inspect(path,q):
    path=Path(path)
    with path.open('rb') as f: magic=f.read(16)
    measure=pdf if magic.startswith(b'%PDF') else eps if magic.startswith(b'%!PS') else tiff
    m=measure(path)
    checks={}
    def add(key,required,value,ok):
        checks[key]={'required':required,'measured':value,'pass':bool(ok)}
    fmt=q['format']
    add('format',fmt,m['format'],fmt==m['format'] and m['pages']==1)
    add('width_mm',q['width_mm'],m['width'],abs(m['width']-q['width_mm'])<=.5)
    add('height_mm','<= '+str(q['max_height_mm']),m['height'],m['height']<=q['max_height_mm']+1e-6)
    size=path.stat().st_size/1048576
    add('file_size_mb','<= '+str(q['max_file_size_mb']),size,size<=q['max_file_size_mb'])
    if fmt=='TIFF':
        add('dpi',q['dpi'],m['dpi'],all(abs(d-q['dpi'])<1e-5 for d in m['axes']))
        add('color_mode',q['color_mode'],m['color'],m['color']==q['color_mode'])
        if q['compression']:
            add('compression',q['compression'],m['compression'],m['compression']==q['compression'])
    else:
        ok=m['fonts'] in ('TrueType','embedded','Type 42') if q['fonts']=='embed' else m['fonts']=='outline'
        add('fonts',q['fonts'],m['fonts'],ok)
        lw=q['min_line_width_pt'] or 0
        add('min_line_width_pt','>= '+str(lw),m['line'],m['line'] is None or m['line']+1e-6>=lw)
        if m['dpi'] is not None:
            add('dpi','>= '+str(q['dpi']),m['dpi'],m['dpi']+1e-5>=q['dpi'])
    if not q['transparency_allowed'] or fmt=='TIFF':
        add('transparency','none','present' if m['alpha'] else 'none',not m['alpha'])
    return {'file':path.name,'checks':checks,'all_pass':all(c['pass'] for c in checks.values())}

if __name__=='__main__':
    import sys
    q=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
    print(json.dumps(inspect(sys.argv[2],q),indent=2,ensure_ascii=False))
