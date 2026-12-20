"""Print-layout and Agg support. No external applications or font downloads."""
from contextlib import contextmanager
from copy import copy
import math
import numpy as np
from matplotlib.backends.backend_agg import RendererAgg
from matplotlib.transforms import Bbox
from matplotlib.path import Path as MplPath
from matplotlib.transforms import Affine2D, TransformedPath


def white(c):
    if c is None:
        return None
    if len(c)<4:
        return tuple(c)+(1.,)
    a=c[3]
    if a<=0:
        return None
    return tuple(1.-a+a*x for x in c[:3])+(1.,)


def colors(cs):
    if not len(cs):
        return cs
    v=np.array(cs,dtype=float,copy=True)
    mask=v[:,3]>0
    v[mask,:3]=1-(1-v[mask,:3])*v[mask,3:4]
    v[mask,3]=1
    return v


def image_on_white(im):
    if im.ndim==3 and im.shape[-1]==4 and im.size and im[:,:,3].min()<255:
        im=im.copy()
        for u in range(0,len(im),128):
            part=im[u:u+128]
            a=part[:,:,3:4].astype(np.float32)/255
            part[:,:,:3]=np.rint(part[:,:,:3]*a+255*(1-a)).astype(np.uint8)
            # Pixels outside the artist remain unpainted, e.g. a masked cell.
            part[:,:,3]=np.where(part[:,:,3]>0,255,0)
    return im


def painted_rects(alpha):
    """Merge vertically repeated runs without filling holes in a masked image."""
    active={}
    for row,values in enumerate(alpha):
        live=(values!=0)
        edges=np.flatnonzero(np.diff(live,prepend=False,append=False))
        runs={tuple(map(int,pair)) for pair in edges.reshape(-1,2)}
        for key in sorted(active.keys()-runs):
            yield key[0],active.pop(key),key[1],row
        for key in sorted(runs):
            active.setdefault(key,row)
    for key,first in sorted(active.items()):
        yield key[0],first,key[1],len(alpha)


def flat_vector_image(renderer, draw, gc, x, y, im, transform):
    """Keep missing pixels unpainted, with no PDF alpha channel or soft mask."""
    if not (im.ndim==3 and im.shape[-1]==4 and im.size) or im[:,:,3].min()==255:
        return draw(renderer,gc,x,y,im,transform)
    alpha=im[:,:,3]
    if not alpha.any(): return
    flat=image_on_white(im)
    flat[:,:,3]=255
    if not alpha.all():
        h,w=alpha.shape
        step=1./renderer.get_image_magnification()
        if gc.get_clip_path()[0] is not None:
            # Retain the artist's own non-rectangular clipping path.
            for l,b,r,t in painted_rects(alpha):
                patch=np.ascontiguousarray(flat[b:t,l:r])
                if transform is None:
                    draw(renderer,gc,x+l*step,y+b*step,patch,None)
                else:
                    local=Affine2D().scale((r-l)/w,(t-b)/h).translate(l/w,b/h)
                    draw(renderer,gc,x,y,patch,local+transform)
            return
        boxes=np.asarray(list(painted_rects(alpha)),dtype=float)
        vertices=boxes[:,[0,1,2,1,2,3,0,3,0,1]].reshape(-1,2)
        codes=np.tile(np.array([1,2,2,2,79],np.uint8),len(boxes))
        placement=(Affine2D().scale(step) if transform is None else
                   Affine2D().scale(1./w,1./h)+transform)
        gc.set_clip_path(TransformedPath(MplPath(vertices,codes),placement+Affine2D().translate(x,y)))
    return draw(renderer,gc,x,y,flat,transform)


def opaque_gc(gc):
    g=copy(gc)
    color=white(gc.get_rgb())
    g.set_alpha(None)
    if color is None:
        g.set_linewidth(0)
    g.set_foreground(color or (0,0,0,0),isRGBA=True)
    if getattr(g,'_hatch_color',None) is not None:
        g._hatch_color=white(g._hatch_color) or (0.,0.,0.,0.)
    return g


@contextmanager
def flat_agg():
    """Flatten each drawn object before rasterization, including native Agg calls."""
    init=RendererAgg._update_methods
    path=RendererAgg.draw_path
    text=RendererAgg.draw_text

    def paths(self,gc,p,t,rgbFace=None):
        return path(self,opaque_gc(gc),p,t,white(rgbFace))

    def texts(self,gc,x,y,s,prop,angle,ismath=False,mtext=None):
        if white(gc.get_rgb()) is not None:
            return text(self,opaque_gc(gc),x,y,s,prop,angle,ismath,mtext)

    def setup(self):
        init(self)
        original=self._renderer
        def markers(gc,p,t,points,trans,rgbFace=None):
            return original.draw_markers(opaque_gc(gc),p,t,points,trans,white(rgbFace))
        def collection(gc,trans,paths,transforms,offsets,offset_trans,face,edge,*rest):
            return original.draw_path_collection(opaque_gc(gc),trans,paths,transforms,
                offsets,offset_trans,colors(face),colors(edge),*rest)
        def mesh(gc,trans,w,h,coordinates,offsets,offtrans,face,aa,edge):
            return original.draw_quad_mesh(opaque_gc(gc),trans,w,h,coordinates,
                offsets,offtrans,colors(face),aa,colors(edge))
        def image(gc,x,y,im,*args):
            return original.draw_image(opaque_gc(gc),x,y,image_on_white(im),*args)
        self.draw_markers=markers
        self.draw_path_collection=collection
        self.draw_quad_mesh=mesh
        self.draw_image=image

    try:
        RendererAgg._update_methods=setup
        RendererAgg.draw_path=paths
        RendererAgg.draw_text=texts
        yield
    finally:
        RendererAgg._update_methods=init
        RendererAgg.draw_path=path
        RendererAgg.draw_text=text


def tidy(fig,canvas):
    """Use measured label overhangs to open gutters in regular subplot grids."""
    axes=[a for a in fig.axes if a.get_visible() and a.get_label()!='<colorbar>'
          and a.get_axes_locator() is None and a.get_aspect()=='auto']
    for _ in range(3 if len(axes)>1 else 0):
        r=canvas.get_renderer()
        boxes=[a.bbox.frozen() for a in axes]
        ink=[a.get_tightbbox(r) for a in axes]
        delta=[[0.,0.,0.,0.] for a in axes]
        margin=fig.dpi*2.8/72
        for i,l in enumerate(boxes):
            for j,b in enumerate(boxes):
                if i==j or ink[i] is None or ink[j] is None: continue
                if l.x1<=b.x0 and min(l.y1,b.y1)>max(l.y0,b.y0):
                    overlap=ink[i].x1+margin-ink[j].x0
                    if 0<overlap<.6*min(l.width,b.width):
                        delta[i][2]=max(delta[i][2],overlap*.55)
                        delta[j][0]=max(delta[j][0],overlap*.55)
                if l.y1<=b.y0 and min(l.x1,b.x1)>max(l.x0,b.x0):
                    overlap=ink[i].y1+margin-ink[j].y0
                    if 0<overlap<.6*min(l.height,b.height):
                        delta[i][3]=max(delta[i][3],overlap*.55)
                        delta[j][1]=max(delta[j][1],overlap*.55)
        if max(map(max,delta),default=0)<.25: break
        for ax,b,(l,d,u,t) in zip(axes,boxes,delta):
            if l+d+u+t and l+u<b.width*.48 and d+t<b.height*.48:
                box=Bbox.from_extents(b.x0+l,b.y0+d,b.x1-u,b.y1-t)
                ax.set_position(box.transformed(fig.transFigure.inverted()))
                ax.set_in_layout(True)
        canvas.draw()

    if not fig.legends or not fig.axes: return
    r=canvas.get_renderer()
    boxes=[a.get_tightbbox(r) for a in fig.axes if a.get_visible()]
    boxes=[b for b in boxes if b is not None and np.isfinite(b.extents).all()]
    if not boxes: return
    boundary=Bbox.union(boxes)
    frame=Bbox.union([a.bbox for a in fig.axes if a.get_visible()])
    for legend in fig.legends:
        if not legend.get_visible(): continue
        b=legend.get_window_extent(r)
        x,y=(b.x0+b.x1)/2,(b.y0+b.y1)/2
        pad=fig.dpi*3./72
        dx=dy=0.
        if y<frame.y0: dy=min(0,boundary.y0-pad-b.y1)
        elif y>frame.y1: dy=max(0,boundary.y1+pad-b.y0)
        elif x<frame.x0: dx=min(0,boundary.x0-pad-b.x1)
        elif x>frame.x1: dx=max(0,boundary.x1+pad-b.x0)
        if abs(dx)+abs(dy)>.1:
            anchor=legend.get_bbox_to_anchor().translated(dx,dy)
            legend.set_bbox_to_anchor(anchor.transformed(fig.transFigure.inverted()),transform=fig.transFigure)
            canvas.draw()
        boundary=Bbox.union([boundary,legend.get_window_extent(canvas.get_renderer())])
