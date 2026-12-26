"""Carry an explicitly authorized native trendline label into LibreOffice's ODP model."""
from collections import Counter
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from lxml import etree as E
from retain import EQUATION,equation_corner
import subprocess,re,hashlib,shutil

CH='{urn:oasis:names:tc:opendocument:xmlns:chart:1.0}'
SVG='{urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0}'
DRAW='{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}'
LINK='{http://www.w3.org/1999/xlink}href'


def select(plan,doc):
    corners={}
    for i,row in enumerate(plan['pages']):
        moves=[b['native']['equation_move'] for b in row['blocks'] if b.get('native',{}).get('equation_move')]
        if not moves:continue
        charts=[s for s in doc.slides[i].shapes if s.has_chart]
        if (len(charts)!=1 or len(moves)!=1 or len(row['blocks'])!=1 or
                equation_corner(charts[0].chart._element)!=moves[0]['corner']):
            raise ValueError('Expected one authorized native chart in a dedicated slide')
        corners[i]=moves[0]['corner']
    return corners


def read_parts(src):
    with ZipFile(src) as z:
        if z.testzip() or len(set(z.namelist()))!=len(z.namelist()):raise ValueError('Damaged ODP')
        return {k:z.read(k) for k in z.namelist()}


def translate(parts,corners):
    """Only add svg:x/y to a single displayed native equation. Never replace the fit with text."""
    updated=parts.copy()
    root=E.fromstring(parts['content.xml'])
    pages=root.findall('.//'+DRAW+'page')
    for i,corner in corners.items():
        objects=pages[i].findall('.//'+DRAW+'object')
        if len(objects)!=1:raise ValueError('Equation ownership is ambiguous')
        target=objects[0].get(LINK,'')
        if (not re.fullmatch(r'\./Object \d+',target) or
                sum(n.get(LINK)==target for n in root.iter(DRAW+'object'))!=1):
            raise ValueError('Shared or external equation source')
        part=target[2:]+'/content.xml'
        data=parts[part]
        chart=E.fromstring(data).find('.//'+CH+'chart')
        region=chart.find('.//'+CH+'coordinate-region')
        eq,=chart.findall('.//'+CH+'equation')
        if (any(eq.get(CH+'display-'+k)!='true' for k in ['equation','r-square'])
                or any(eq.get(SVG+k) is not None for k in ['x','y']) or data.count(b'<chart:equation ')!=1):
            raise ValueError('ODP equation already placed, hidden or ambiguous')
        def cm(obj,key):
            value=obj.get(SVG+key,'')
            if not re.fullmatch(r'\d+(?:\.\d+)?cm',value):raise ValueError('Unknown ODP chart units')
            return float(value[:-2])
        # OOXML edge mode is relative to the plot origin with chart-size units.
        x,y=EQUATION[corner]
        left=cm(region,'x')+cm(chart,'width')*x
        top=cm(region,'y')+cm(chart,'height')*y
        prefix=('<chart:equation svg:x="%.5fcm" svg:y="%.5fcm" '%(left,top)).encode()
        updated[part]=data.replace(b'<chart:equation ',prefix)
    return updated


def verify(folder,corners):
    from pdf_api import fitz
    source=folder/'source-layout.odp'
    printfile=folder/'print-layout.odp'
    before=folder/'native-import.pdf'
    after=folder/'talk.pdf'
    if translate(read_parts(source),corners)!=read_parts(printfile):
        raise ValueError('ODP changed beyond the requested positions')
    with fitz.open(before) as a,fitz.open(after) as b:
        if len(a)!=len(b):raise ValueError('Page count changed in print layout')
        for i in range(len(a)):
            if Counter(t[4] for t in a[i].get_text('words'))!=Counter(t[4] for t in b[i].get_text('words')):
                raise ValueError('Printed content changed on page '+str(i+1))
            if i not in corners and a[i].get_pixmap().samples!=b[i].get_pixmap().samples:
                raise ValueError('Non-target page changed on ODP import')
    return dict(method='LibreOffice native ODP equation layout',positions=[dict(page=i+1,corner=c) for i,c in corners.items()],
                files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (source,printfile,before,after)},
                limitation='LibreOffice can ignore equation coordinates on direct PPTX import. Use the verified PDF for print or the native ODP for LibreOffice.')


def export(office,tmp,src,folder,corners):
    from runtime_budget import remaining
    tmp=Path(tmp)
    def convert(path,fmt):
        dest=tmp/(path.stem+'.'+fmt)
        cmd=[office,'-env:UserInstallation='+(tmp/'profile').as_uri(),'--headless',
             '--convert-to',fmt,'--outdir',str(tmp),str(path.resolve())]
        subprocess.run(cmd,timeout=remaining(90,4),capture_output=True,check=True)
        if not dest.is_file():raise ValueError('LibreOffice did not produce '+fmt)
        return dest
    unplaced=convert(src,'odp')
    shutil.copyfile(unplaced,folder/'source-layout.odp')
    data=translate(read_parts(unplaced),corners)
    printfile=folder/'print-layout.odp'
    with ZipFile(printfile,'w') as z:
        z.writestr('mimetype',data.pop('mimetype'))
        for name,content in data.items():z.writestr(name,content,compress_type=ZIP_DEFLATED)
    target=folder/'talk.pdf'
    adjusted=convert(printfile,'pdf')
    shutil.copyfile(target,folder/'native-import.pdf')
    shutil.copyfile(adjusted,target)
    return verify(folder,corners)
