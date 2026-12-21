"""Check emitted heatmap geometry and actual colors, independently of the figure manifest."""
import math
import re
from PIL import Image, ImageColor

SVG="{http://www.w3.org/2000/svg}"
NUMBER=r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def style(node):
    result=dict(node.attrib)
    result.update({k.strip():v.strip() for k,v in (part.split(':',1)
                   for part in node.get("style","").split(';') if ':' in part)})
    return result


def visible(node,parents):
    while node is not None:
        attrs=style(node)
        if (attrs.get('display')=='none' or attrs.get('visibility') in ('collapse','hidden')
            or any(float(attrs.get(k,'1'))!=1 for k in ('opacity','fill-opacity'))
            or any(k in attrs for k in ('filter','mask','transform'))):
            raise ValueError('heatmap hidden, transformed or altered group')
        node=parents.get(node)


def pixels(im,box,i,j,dim,color):
    left,top,right,bottom=box
    w=(right-left)/dim
    h=(bottom-top)/dim
    # Sample near all four corners to stay clear of the printed numerical label.
    pad=lambda length:min(.22,max(.092,2.0/length))
    nx,ny=pad(w),pad(h)
    samples=[]
    for u in (nx,1-nx):
        for v in (ny,1-ny):
            px=int(left+w*(j+u))
            py=int(top+h*(i+v))
            if not 0<=px<im.width or not 0<=py<im.height:
                raise ValueError('heatmap sample outside page')
            got=im.getpixel((px,py))
            samples.append(max(abs(a-b) for a,b in zip(got[:3],color))<=3 and got[3]==255)
    if sum(samples)<3:
        raise ValueError(f'heatmap raster color or position mismatch at {i},{j}')


def verify(folder,root,nodes,window,marks,colors):
    n=len(colors)
    parents={child:p for p in root.iter() for child in p}
    if sum(k.startswith("heat-") for k in nodes)!=n*n:
        raise ValueError('heatmap vector cell count')
    left,top,right,bottom=window
    w,h=(right-left)/n,(bottom-top)/n
    if min(w,h)<=0: raise ValueError('heatmap invalid vector window')
    with Image.open(folder/'figure.png') as raster:
        im=raster.convert('RGBA')
        dims=marks.get('size_mm',[])
        if len(dims)!=2 or any(abs(v*marks['dpi']/25.4-p)>1.01 for v,p in zip(dims,im.size)):
            raise ValueError('heatmap raster size')
        box=marks.get('heatmap_window_px',[])
        if (len(box)!=4 or not all(math.isfinite(z) for z in box) or box[2]<=box[0] or box[3]<=box[1] or
            any(abs(z-v*marks['dpi']/72) > max(8,.045*max(im.size)) for z,v in zip(box,window))):
            raise ValueError('heatmap pixel and vector windows disagree')
        for i,row in enumerate(colors):
            for j,color in enumerate(row):
                obj=nodes.get(f'heat-{i}-{j}')
                path=obj.find(SVG+'path') if obj is not None else None
                if path is None or len(obj)!=1: raise ValueError('heatmap missing cell')
                visible(path,parents)
                label=nodes.get(f'data-cell-{i}-{j}')
                if label is not None: visible(label,parents)
                x,y=left+j*w,top+i*h
                coords=[float(a) for a in re.findall(NUMBER,path.get('d',''))]
                expected=[x,y,x+w,y,x+w,y+h,x,y+h]
                if (len(coords)!=8 or re.sub(r'\s+|'+NUMBER,'',path.get('d','')).lower()!='mlllz'
                    or not all(abs(a-b)<.02 for a,b in zip(coords,expected))
                    or style(path).get('fill','').lower()!=color):
                    raise ValueError(f'heatmap vector color or position mismatch at {i},{j}')
                pixels(im,box,i,j,n,ImageColor.getrgb(color))
    with Image.open(folder/'gray.png') as grey:
        if grey.size!=im.size or grey.convert('L').tobytes()!=im.convert('L').tobytes():
            raise ValueError('heatmap monochrome proof does not match color PNG')
