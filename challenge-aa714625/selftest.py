"""Exercise every exporter, independently inspect, and reject an impossible cap."""
import json, sys
from pathlib import Path
from export_artwork import main
from preflight import inspect

def test(out):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    q=dict(journal='Fixture',width_mm=92,max_height_mm=62,dpi=300,color_mode='RGB',
           transparency_allowed=False,max_file_size_mb=5)
    for i,(fmt,option) in enumerate([('PDF','embed'),('PDF','outline'),('EPS','embed'),('EPS','outline'),
                                    ('TIFF','Grayscale'),('TIFF','CMYK'),('TIFF','RGB')]):
        d=out/str(i)
        d.mkdir()
        cfg=d/'spec.json'
        raster=fmt=='TIFF'
        q.update(format=fmt,file_name='sample.'+fmt.lower(),color_mode=option if raster else 'RGB',
                 fonts=None if raster else option,min_line_width_pt=None if raster else .55,
                 compression='LZW' if raster and i!=6 else None)
        cfg.write_text(json.dumps(q,indent=2),encoding='utf-8')
        result=main(cfg,Path(__file__).with_name('example.py'),d)
        f=d/q['file_name']
        saved=json.loads((d/'preflight.json').read_text(encoding='utf-8'))
        assert saved==inspect(f,q)==result
        print({k:c['measured'] for k,c in result['checks'].items()},flush=True)
        assert result['all_pass'],result
        assert not inspect(f,dict(q,max_file_size_mb=0))['all_pass']
    print('Passed seven cases and seven negative controls.')
if __name__=='__main__': test(sys.argv[1])
