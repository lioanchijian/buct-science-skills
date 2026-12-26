"""Check visible paint in the PDF, separately from extractable text and object geometry."""
import re
from collections import Counter

BASE14={'Courier','Courier-Bold','Courier-Oblique','Courier-BoldOblique',
        'Helvetica','Helvetica-Bold','Helvetica-Oblique','Helvetica-BoldOblique',
        'Times-Roman','Times-Bold','Times-Italic','Times-BoldItalic','Symbol','ZapfDingbats'}


def touches(a,b,rect,pad=0):
    """Clip one straight center line to a closed rectangle, including endpoints."""
    lo,hi=0.,1.
    for x,y,left,right in ((a.x,b.x,rect.x0,rect.x1),(a.y,b.y,rect.y0,rect.y1)):
        step=y-x
        if step==0:
            if not left-pad<=x<=right+pad:return False
        else:
            u=(left-pad-x)/step
            v=(right+pad-x)/step
            lo=max(lo,min(u,v))
            hi=min(hi,max(u,v))
            if lo>hi:return False
    return True


def stroke_clear(path,rect):
    """Only discard proven disjoint strokes. Allow a full line width for caps and rounding."""
    from math import isfinite
    if (path['type']!='s' or path['stroke_opacity']!=1 or path.get('closePath') or
            not 0<path['width']<=1 or len(path['items'])!=1 or path['items'][0][0]!='l'):return False
    _,a,b=path['items'][0]
    return (all(isfinite(x) for x in (*a,*b,*rect)) and
            not touches(a,b,rect,float(path['width'])+.5))


def filled_line(path):
    """Recover a narrow diagonal drawn as a filled outline, including round caps."""
    from math import hypot,isfinite
    from pdf_api import fitz
    if path.get('type')!='f' or path.get('fill_opacity',0)<=.01:return None
    edges=path.get('items',())
    if not 3<=len(edges)<=256 or any(e[0]!='l' for e in edges):return None
    if any(prev[2]!=cur[1] for prev,cur in zip(edges,edges[1:])):return None
    points=[e[1] for e in edges]+[edges[-1][2]]
    if not all(isfinite(v) for p in points for v in p):return None
    _,a,b=max(edges,key=lambda e:hypot(e[2].x-e[1].x,e[2].y-e[1].y))
    length=hypot(b.x-a.x,b.y-a.y)
    if length<3:return None
    u,v=(b.x-a.x)/length,(b.y-a.y)/length
    along=[u*p.x+v*p.y for p in points]
    across=[-v*p.x+u*p.y for p in points]
    lo,hi=min(along),max(along)
    width=max(across)-min(across)
    if not .02<=width<=3 or hi-lo<max(8,10*width) or min(abs(u),abs(v))<.0001:return None
    mid=(min(across)+max(across))/2
    def center(t):return fitz.Point(u*t-v*mid,v*t+u*mid)
    return center(lo),center(hi),width


def audit(page,checks,rectangular):
    from pdf_api import fitz
    issues=[]
    def flag(message,**details):
        issues.append(dict(status='review',role='pdf_ink',found=False,reason=message,**details))
    expected=Counter(''.join(q.get('text','') for q in checks))
    text=page.get_text()
    tokens=set(re.findall(r'\(cid:\s*\d+\)|\.notdef|\ufffd',text,re.I))
    tokens.update(k for k in ('□','▯') if text.count(k)>expected[k])
    if tokens:flag('Possible font substitution or missing glyph',tokens=sorted(tokens))
    try:
        missing=sorted({f[3].split('+')[-1] for f in page.get_fonts() if f[1] in ('n/a','')})
    except (ValueError,RuntimeError,AttributeError,IndexError):
        missing=None
    if missing is None:flag('Cannot inspect font embedding')
    elif set(missing)-BASE14:flag('Nonstandard font has no embedded outlines',fonts=sorted(set(missing)-BASE14))
    try:
        trace=page.get_texttrace()
        masks=[]
        strokes=[]
        # Only a *later* opaque filled rectangle can prove coverage here.
        # Other layers are left to geometric collision and visual inspection.
        if trace:
            first=min(rec['seqno'] for rec in trace)
            for path in page.get_drawings():
                line=filled_line(path)
                if line:strokes.append((path['seqno'],*line))
                if (path.get('type')=='s' and path.get('stroke_opacity',1)>.01 and
                        path.get('width',0)>0 and len(path.get('items',()))==1 and path['items'][0][0]=='l'):
                    _,a,b=path['items'][0]
                    # A fine horizontal grid behind a label has a separate contrast check.
                    if path['seqno']>first or a.y!=b.y:
                        strokes.append((path['seqno'],a,b,path['width']))
                if (path['seqno']>first and path.get('fill_opacity')==1 and
                    path.get('fill') is not None and not path['rect'].is_empty and
                    rectangular(path,path['rect'])):
                    masks.append((path['seqno'],path['rect']))
        occluded=[]
        crossings=[]
        hidden=[]
        absent=[]
        for rec in trace:
            seq=rec['seqno']
            for code,gid,_,bbox in rec['chars']:
                if code<0:continue
                ch=chr(code)
                if ch.isspace() or ch in '\u200b\u200c\u200d\u00ad\ufeff':continue
                if rec['type']==3 or rec.get('opacity',1)<=.01:hidden.append(ch)
                if gid==0:absent.append(ch)
                number=ch.isdecimal() or ch in '%‰'
                if not masks and not (number and strokes):continue
                rect=fitz.Rect(bbox)
                if rect.is_empty:continue
                if number and strokes:
                    # Test the center of a value, not side bearings or line spacing.
                    dx,dy=rect.width*.16,rect.height*.24
                    center=rect+(dx,dy,-dx,-dy)
                    for when,a,b,width in strokes:
                        if when<seq and a.y==b.y:continue
                        if touches(a,b,center,width/2):
                            crossings.append(dict(text=ch,box_pt=[round(x,2) for x in rect],after=when>seq))
                            break
                if any(later>seq and cover.contains(rect) for later,cover in masks):
                    occluded.append(dict(text=ch,box_pt=[round(x,2) for x in rect]))
        if hidden:flag('Invisible PDF text is not evidence',text=''.join(hidden)[:100])
        if absent:flag('Font returned missing glyph ID',text=''.join(absent)[:100])
        if crossings:flag('Stroke crosses a numeric glyph. Review the printed value',hits=crossings[:18],count=len(crossings))
        if occluded:flag('Later opaque rectangle covers text',covered=occluded[:18],count=len(occluded))
    except (ValueError,TypeError,RuntimeError,AttributeError,KeyError,IndexError,OverflowError) as e:
        flag('Text paint inspection unavailable: '+type(e).__name__)
    return dict(unembedded_fonts=missing,replacement_glyphs=sorted(tokens),review=issues)
