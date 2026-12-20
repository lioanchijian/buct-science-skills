"""Cross-check overlapping colors and the space between outside legends and labels."""
import json
import tempfile
from pathlib import Path
from io import BytesIO
from PIL import Image
from export_artwork import main
from preflight import fitz


def test(root):
    src=root/'fixture.py'
    spec=root/'spec.json'
    q=dict(journal='Synthetic test',width_mm=89,max_height_mm=140,dpi=300,color_mode='RGB',
           transparency_allowed=False,max_file_size_mb=5,compression=None)
    src.write_text("""import matplotlib.pyplot as p
from matplotlib.patches import Rectangle
def make_figure():
    fig=p.figure(figsize=(6,3))
    a=fig.add_axes([.05,.1,.9,.8])
    a.set_axis_off()
    a.add_patch(Rectangle((0,0),.5,1,facecolor='blue',edgecolor='none'))
    a.add_patch(Rectangle((.05,.23),.90,.54,facecolor='red',edgecolor='none',alpha=.5))
    a.text(.42,.88,'Control')
    a.plot([0,1],[.12,.12],lw=.07)
    return fig
""",encoding='utf8')
    for fmt in ['PDF','TIFF']:
        file='patch.'+fmt.lower()
        q.update(format=fmt,file_name=file,fonts='embed' if fmt=='PDF' else None,
                 min_line_width_pt=.5 if fmt=='PDF' else None)
        spec.write_text(json.dumps(q),encoding='utf8')
        assert main(spec,src,root)['all_pass']
        data=(root/file).read_bytes()
        if fmt=='TIFF':
            im=Image.open(BytesIO(data)).convert('RGB')
        else:
            with fitz.open(stream=data,filetype='pdf') as doc:
                pm=doc[0].get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
                im=Image.frombytes('RGB',(pm.width,pm.height),pm.samples)
        vals=[im.getpixel((int(im.width*x),im.height//2)) for x in (.25,.75)]
        assert all(max(abs(c-b) for c,b in zip(v,(255,128,128)))<=2 for v in vals),vals
        print(fmt,'white-equivalent red on two backgrounds',vals)
    src.write_text("""import matplotlib.pyplot as p
def make_figure():
    fig,axs=p.subplots(1,2,figsize=(7.2,3.6))
    for i,a in enumerate(axs):
        for j in range(3):
            a.plot([1,2,3],[j+1,j+2,j+1],label='Trial '+str(j+1),lw=.12)
        a.set_title('Sample '+str(i+1))
        a.set_xlabel('Incubation time (minutes)')
        a.set_ylabel('Relative abundance (%)')
    fig.suptitle('Paired sensor panels')
    fig.legend(*axs[0].get_legend_handles_labels(),loc='lower center',ncol=3,bbox_to_anchor=(.5,-.13))
    fig.tight_layout()
    return fig
""",encoding='utf8')
    q.update(format='PDF',file_name='two.pdf',fonts='embed',min_line_width_pt=.55)
    spec.write_text(json.dumps(q),encoding='utf8')
    assert main(spec,src,root)['all_pass']
    with fitz.open(stream=(root/'two.pdf').read_bytes(),filetype='pdf') as doc:
        words=doc[0].get_text('words')
        xl=[r[3] for r in words if r[4]=='Incubation']
        key=[r[1] for r in words if r[4]=='Trial']
        assert len(xl)==2 and len(key)==3 and min(key)>max(xl), (xl,key)
        print('Two axis titles separated from legend by',round(min(key)-max(xl),2),'pt')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as temp:
        test(Path(temp))
