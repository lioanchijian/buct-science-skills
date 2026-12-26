"""python export_artwork.py rules.json drawing.py output_dir"""
import base64, contextlib, copy, functools, json, math, re, runpy, sys, zlib
from inspect import signature
from pathlib import Path

import matplotlib as mpl
mpl.use('Agg',force=True)
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.text import Text
from matplotlib.transforms import Bbox
from matplotlib.image import AxesImage
from matplotlib.backend_bases import RendererBase
from PIL import Image
import numpy as np

from preflight import inspect
from print_support import white, flat_agg, tidy, flat_vector_image

@contextlib.contextmanager
def controls(fmt,rule):
    from matplotlib.backends.backend_pdf import RendererPdf
    from matplotlib.backends.backend_ps import RendererPS
    cls=RendererPdf if fmt=='PDF' else RendererPS
    flat=fmt=='EPS' or not rule['transparency_allowed']
    floor=float(rule.get('min_line_width_pt') or 0)
    limit=floor+0.002 if floor else 0.
    outline=RendererBase._draw_text_as_path if rule['fonts']=='outline' else None
    with_artist=outline is not None and 'mtext' in signature(outline).parameters
    old={}
    def patch(name,func):
        old[name]=getattr(cls,name)
        setattr(cls,name,func)
    def prepare(gc):
        g=copy.copy(gc)
        width=gc.get_linewidth()
        if width>0:
            g.set_linewidth(max(limit,width))
            phase,dashes=gc.get_dashes()
            if width<limit and dashes is not None and len(dashes) and max(dashes)<limit:
                ratio=limit/width
                g.set_dashes((phase or 0)*ratio,[v*ratio for v in dashes])
        if flat:
            rgb=white(gc.get_rgb())
            if rgb is None: g.set_linewidth(0)
            g.set_alpha(None)
            g.set_foreground(rgb or (0,0,0,1),isRGBA=True)
            if getattr(g,'_hatch_color',None) is not None:
                g._hatch_color=white(g._hatch_color) or (0.,0.,0.,1.)
        return g
    def path(self,gc,path,transform,rgbFace=None):
        return old['draw_path'](self,prepare(gc),path,transform,white(rgbFace) if flat else rgbFace)
    def markers(self,gc,marker_path,marker_trans,path,trans,rgbFace=None):
        return old['draw_markers'](self,prepare(gc),marker_path,marker_trans,path,trans,white(rgbFace) if flat else rgbFace)
    def text(self,gc,x,y,s,prop,angle,ismath=False,mtext=None):
        if not s or white(gc.get_rgb()) is None: return
        g=prepare(gc)
        if outline is not None:
            if with_artist:return outline(self,g,x,y,s,prop,angle,ismath,mtext=mtext)
            return outline(self,g,x,y,s,prop,angle,ismath)
        return old['draw_text'](self,g,x,y,s,prop,angle,ismath,mtext)
    def image(self,gc,x,y,im,transform=None):
        if flat:
            return flat_vector_image(self,old['draw_image'],prepare(gc),x,y,im,transform)
        return old['draw_image'](self,prepare(gc),x,y,im,transform)
    def collection(self,gc,master_transform,paths,all_transforms,offsets,offset_trans,
                   facecolors,edgecolors,linewidths,linestyles,antialiaseds,urls,offset_position):
        def colors(cs):
            if not flat or not len(cs): return cs
            v=np.array(cs,copy=True)
            mask=v[:,3]>0
            v[mask,:3]=1-(1-v[mask,:3])*v[mask,3:4]
            v[mask,3]=1
            return v
        widths=np.asarray(linewidths)
        # Represent an absent edge by an empty array, not a transparent stroke.
        if flat and len(edgecolors) and not np.any(np.asarray(edgecolors)[:,3]): edgecolors=[]
        if flat and len(facecolors) and not np.any(np.asarray(facecolors)[:,3]): facecolors=[]
        return old['draw_path_collection'](self,prepare(gc),master_transform,paths,all_transforms,
            offsets,offset_trans,colors(facecolors),colors(edgecolors),
            np.where(widths>0,np.maximum(widths,limit),0),linestyles,antialiaseds,urls,offset_position)
    patch('draw_path',path)
    patch('draw_markers',markers)
    patch('draw_text',text)
    patch('draw_image',image)
    patch('draw_path_collection',collection)
    try: yield
    finally:
        for k,v in old.items(): setattr(cls,k,v)

def layout(fig,rule):
    W=rule['width_mm']/25.4
    ow,oh=fig.get_size_inches()
    H=min(W*oh/ow,rule['max_height_mm']/25.4-.002)
    if rule['format']=='TIFF':
        dpi=rule['dpi']
        W=(round(W*dpi)+.01)/dpi
        H=(math.floor(H*dpi)+.01)/dpi
    if min(W,H)<=0: raise ValueError('nonpositive target size')
    # Freeze intentional axes positions. Use a measured, fixed-size print window
    # instead of savefig.bbox=tight which would change the requested width.
    if hasattr(fig,'set_layout_engine'): fig.set_layout_engine(None)
    else:
        fig.set_tight_layout(False)
        fig.set_constrained_layout(False)
    fig.set_dpi(144)
    canvas=FigureCanvasAgg(fig)
    for ax in fig.axes:
        ax.set_rasterization_zorder(None)
        ax.get_xticklabels()
        ax.get_yticklabels()
    for a in fig.findobj():
        if isinstance(a,AxesImage) and rule['format']!='TIFF':
            if a.get_interpolation()=='none': a.set_interpolation('nearest')
        if a.get_rasterized() and not isinstance(a,AxesImage): a.set_rasterized(False)
        if isinstance(a,Text): a.set_usetex(False)
    fonts=[(t,t.get_fontsize()) for t in fig.findobj(match=Text)]
    axes=[(a,a.get_position(original=True).frozen(),a.get_in_layout(),
           a.xaxis.labelpad,a.yaxis.labelpad) for a in fig.axes]
    anchors=[(l,l.get_bbox_to_anchor().transformed(fig.transFigure.inverted()).frozen())
             for l in fig.legends]
    factor=min(W/ow,H/oh)
    scale=min(1.,max(.52,factor**.74))
    fw,fh=W*.98,H*.98
    # Work with the union of visible axes, figure annotations and outside legends.
    for trial in range(10):
        for t,s in fonts: t.set_fontsize(max(2.0,s*scale))
        fig.set_size_inches(fw,fh,forward=False)
        for ax,pos,in_layout,xpad,ypad in axes:
            ax.xaxis.labelpad=xpad*scale
            ax.yaxis.labelpad=ypad*scale
            if trial:
                ax.set_position(pos)
                ax.set_in_layout(in_layout)
        for l,box in anchors:
            l.set_bbox_to_anchor(box,transform=fig.transFigure)
        canvas.draw()
        tidy(fig,canvas)
        renderer=canvas.get_renderer()
        bounds=[fig.get_tightbbox(renderer)]
        for artist in list(fig.legends)+list(fig.texts)+[a.get_legend() for a in fig.axes]:
            if artist is not None and artist.get_visible():
                b=artist.get_window_extent(renderer).transformed(fig.dpi_scale_trans.inverted())
                if np.isfinite(b.extents).all() and b.width and b.height: bounds.append(b)
        b=Bbox.union(bounds)
        pad=min(.06,min(W,H)*.023)
        rx=(W-2*pad)/max(.001,b.width)
        ry=(H-2*pad)/max(.001,b.height)
        if min(rx,ry)>=1: break
        r=min(rx,ry)
        if trial<3 or r>.94:
            fw*=min(1.,rx*.989)
            fh*=min(1.,ry*.989)
        scale*=min(.984,max(.80,r))
    if min(rx,ry)<.99: print('warning: layout still exceeds page, review source labels',file=sys.stderr)
    return Bbox.from_bounds((b.x0+b.x1-W)/2,(b.y0+b.y1-H)/2,W,H)

def eps_finish(path,rule):
    # Older PS backends round marker widths to tenths. Clamp actual PS commands.
    data=path.read_bytes()
    # Legacy mpl emits a conditional Type 3 fallback for printers without
    # TrueType support. Require a real Type 42 interpreter for embedded text.
    data=re.sub(rb'(?ms)^systemdict/resourcestatus known\s+\{42 /FontType resourcestatus.*?^/FontType 3 def\s+/TrueState.*?^\}if\s+(?=FontName currentdict end definefont pop)',b'\n',data)
    # A zero origin also keeps integer and high-resolution DSC bounds close.
    bounds=re.search(rb'(?m)^%%HiResBoundingBox: +([^\n]+)',data)
    shift=re.search(rb'(%%EndProlog\s+mpldict begin\s+)[-\d.]+ [-\d.]+ translate',data)
    if bounds and shift:
        x,y,u,v=map(float,bounds[1].split())
        w,h=u-x,v-y
        data=data[:shift.start()]+shift[1]+b'0 0 translate'+data[shift.end():]
        data=re.sub(rb'(?m)^%%HiResBoundingBox: +[^\n]+',f'%%HiResBoundingBox: 0 0 {w:.6f} {h:.6f}'.encode(),data,count=1)
        data=re.sub(rb'(?m)^%%BoundingBox: +[^\n]+',f'%%BoundingBox: 0 0 {math.ceil(w)} {math.ceil(h)}'.encode(),data,count=1)
    floor=rule.get('min_line_width_pt') or 0
    def clamp(m):
        return (('%.6f'%(floor+.002)).encode()+b' setlinewidth') if float(m[1])<floor else m[0]
    data=re.sub(rb'(?<![\w.])([\d.]+(?:e[+-]?\d+)?)\s+setlinewidth\b',clamp,data)
    if len(data)>rule['max_file_size_mb']*1048576:
        # Lossless PostScript Level 3 image transport. Geometry remains unchanged.
        def pack(m):
            raw=bytes.fromhex(m[1].decode('ascii'))
            coded=base64.a85encode(zlib.compress(raw,9),wrapcol=76)+b'~>'
            head=b'currentfile /ASCII85Decode filter /FlateDecode filter false 3 colorimage\n'
            return head+coded+b'\n'
        data=re.sub(rb'\{\s*currentfile DataString readhexstring pop\s*\}\s*bind false 3 colorimage\s+([0-9a-fA-F\s]+)(?=grestore)',pack,data)
        data=re.sub(rb'%%LanguageLevel:\s*\d+',b'%%LanguageLevel: 3',data)
    path.write_bytes(data)

def render(fig,q,path):
    fmt=q['format']
    mpl.rcParams.update({'savefig.bbox':None,'savefig.pad_inches':0,'savefig.transparent':False,
        'savefig.facecolor':'white','pdf.fonttype':42,'ps.fonttype':42,'pdf.use14corefonts':False,
        'ps.useafm':False,'pdf.compression':9,'ps.usedistiller':None,'text.usetex':False,
        'image.composite_image':False,
        'hatch.linewidth':max(mpl.rcParams['hatch.linewidth'],(q.get('min_line_width_pt') or 0)+.002)})
    area=layout(fig,q)
    kw=dict(bbox_inches=area,pad_inches=0,facecolor='white',edgecolor='none',transparent=False)
    if fmt=='TIFF':
        dpi=q['dpi']
        canvas=FigureCanvasAgg(fig)
        # Render the original artists at full output resolution before converting mode.
        import io
        buffer=io.BytesIO()
        with (flat_agg() if not q['transparency_allowed'] else contextlib.nullcontext()):
            fig.savefig(buffer,format='raw',dpi=dpi,**kw)
        dims=tuple(round(s*dpi) for s in [area.width,area.height])
        image=Image.frombuffer('RGBA',dims,buffer.getbuffer(),'raw','RGBA',0,1)
        mode={'RGB':'RGB','CMYK':'CMYK','Grayscale':'L'}[q['color_mode']]
        im=image.convert('RGB')
        del image
        buffer.close()
        if mode!='RGB': im=im.convert(mode)
        compression='tiff_lzw' if q['compression']=='LZW' else 'raw'
        def write(codec):
            with io.BytesIO() as b:
                im.save(b,'TIFF',dpi=(dpi,dpi),compression=codec)
                path.write_bytes(b.getbuffer())
        if not q['compression'] and im.width*im.height*len(im.getbands())>q['max_file_size_mb']*1048576:
            compression='tiff_lzw'
        write(compression)
        if compression=='raw' and path.stat().st_size>q['max_file_size_mb']*1048576: write('tiff_lzw')
    elif fmt in ('PDF','EPS'):
        with controls(fmt,q):
            fig.savefig(path,format=fmt.lower(),dpi=q['dpi']+2,**kw)
        if fmt=='EPS': eps_finish(path,q)
    else: raise ValueError('unknown format '+str(fmt))

def main(config,script,out):
    q=json.loads(Path(config).read_text(encoding='utf-8-sig'))
    name=q['file_name']
    if Path(name).name!=name or name in ('','..','preflight.json','result.json'): raise ValueError('invalid name')
    out=Path(out)
    out.mkdir(parents=True,exist_ok=True)
    path=out/name
    with mpl.rc_context():
        script=Path(script).resolve()
        sys.path.insert(0,str(script.parent))
        try: fig=runpy.run_path(str(script),run_name='artwork_supplier')['make_figure']()
        finally: sys.path.pop(0)
        if not isinstance(fig,Figure): raise TypeError('make_figure must return a Matplotlib Figure')
        try: render(fig,q,path)
        finally:
            import matplotlib.pyplot as plt
            plt.close(fig)
    report=inspect(path,q)
    (out/'preflight.json').write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    print(name,'all_pass =',report['all_pass'])
    return report

if __name__=='__main__':
    if len(sys.argv)!=4: raise SystemExit('usage: export_artwork.py rules.json drawing.py outdir')
    main(*sys.argv[1:])
