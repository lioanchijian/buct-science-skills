"""Verify ink over an opaque, uniform PDF background using vectors plus a second raster."""
from pdf_api import fitz
from pdf_ink import stroke_clear


def uniform(page,span,rect,bg,fg,cache,rectangle):
    """Only one traced, opaque black or white horizontal span. Retain uncertainty elsewhere."""
    if page.rotation or fg not in ((0,0,0),(255,255,255)) or bg==fg:return None
    try:
        if 'trace' not in cache:cache['trace']=page.get_texttrace()
        traces=[a for a in cache['trace'] if rect.intersects(a['bbox'])]
        if len(traces)!=1:return None
        trace=traces[0]
        if (trace['type']!=0 or trace['opacity']!=1 or tuple(trace['dir'])!=(1.,0.) or
                tuple(round(c*255) for c in trace['color'])!=fg or
                ''.join(chr(ch[0]) for ch in trace['chars']).strip()!=span['text'].strip()):return None
        seq=trace['seqno']
        log=cache['log']
        if log[seq][0]!='fill-text':return None
        ink=fitz.Rect(log[seq][1])
        if ink.is_empty or not ink.intersects(rect) or not page.rect.contains(ink) or ink.width*ink.height>50000:return None
        area=rect | ink
        paint=None
        clear=[]
        for index,(op,bounds,*_) in enumerate(log):
            if index==seq or not area.intersects(bounds):continue
            if index>seq or op not in ('fill-path','stroke-path'):return None
            item=cache['paths'][index]
            if op=='stroke-path':
                if not stroke_clear(item,ink):return None
                clear.append(index)
                continue
            if item['type']!='f' or not rectangle(item,area):return None
            paint=tuple(round(c*255) for c in item['fill'])
        if not paint or len(paint)!=3 or max(abs(a-b) for a,b in zip(paint,bg))>1:return None
        # A real foreground and exposed paper must both be present. Reject other colors,
        # patterned regions, masks or opacity changes inconsistent with this single blend.
        from PIL import Image
        pix=page.get_pixmap(matrix=fitz.Matrix(3,3),clip=ink,colorspace=fitz.csRGB,alpha=False)
        rgb=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        colors=rgb.getcolors(2048)
        if not colors:return None
        axis=max(range(3),key=lambda j:abs(fg[j]-paint[j]))
        if abs(fg[axis]-paint[axis])<32:return None
        ink_pixels=background_pixels=0
        for n,c in colors:
            t=(c[axis]-paint[axis])/(fg[axis]-paint[axis])
            if not -.01<=t<=1.01 or any(abs(v-(a+t*(b-a)))>3 for v,a,b in zip(c,paint,fg)):return None
            if t>.97:ink_pixels+=n
            if t<.015:background_pixels+=n
        if ink_pixels<3 or background_pixels<pix.width*pix.height*.15:return None
        worst=tuple(max(0,k-1) for k in paint) if fg==(0,0,0) else tuple(min(255,k+1) for k in paint)
        return worst,dict(ink_pt=[round(x,3) for x in ink],paint_rgb='#%02X%02X%02X'%paint,clear_strokes=clear,
                          ink_pixels=ink_pixels,background_pixels=background_pixels)
    except (KeyError,IndexError,TypeError,AttributeError,ValueError,OverflowError,RuntimeError):
        return None
