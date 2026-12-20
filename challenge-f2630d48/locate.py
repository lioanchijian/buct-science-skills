"""Make an indexed view only for locating raster labels. Never edit this view."""
import sys
from PIL import Image,ImageDraw
im=Image.open(sys.argv[1]).convert('RGB')
step=int(sys.argv[3]) if len(sys.argv)>3 else 100
d=ImageDraw.Draw(im,'RGBA')
for x in range(0,im.width,step):
    d.line((x,0,x,im.height),(255,40,60,85))
    for y in range(0,im.height,step):
        if not x: d.line((0,y,im.width,y),(255,40,60,85))
        d.text((x+2,y+2),str(x)+','+str(y),fill='#be163d')
print('width',im.width,'height',im.height)
im.save(sys.argv[2])
