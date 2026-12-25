"""Monotonic budget shared by generation, render subprocesses, verification and handoff."""
import json,os,platform,sys,subprocess,time,shutil
from pathlib import Path
from importlib.metadata import version,PackageNotFoundError

end=None
events=None

def configure(deadline,log):
    global end,events
    end,events=deadline,log


def remaining(cap=720,reserve=0):
    left=cap if end is None else min(cap,end-time.monotonic()-reserve)
    if left<=0:raise TimeoutError('workflow budget exhausted; keep last verified stage for review')
    return left


def record(name,**details):
    if events:
        with events.open('a',encoding='utf8') as out:
            row=dict(stage=name,remaining_s=round(max(0,end-time.monotonic()),3),**details)
            out.write(json.dumps(row,ensure_ascii=False)+'\n')


def environment():
    deps={}
    for k in ('python-pptx','lxml','Pillow','PyMuPDF','openpyxl','pywin32','jsonschema'):
        try:deps[k]=version(k)
        except PackageNotFoundError:deps[k]=None
    renderer=os.environ.get('SLIDE_RENDERER','auto')
    path=shutil.which('soffice') or shutil.which('libreoffice')
    if renderer=='powerpoint' and os.name=='nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,r'PowerPoint.Application\CurVer') as k:
                path=winreg.QueryValue(k,'')
        except OSError:path=None
    elif path:path=[path,Path(path).stat().st_mtime_ns]
    return dict(python=sys.version,executable=sys.executable,os=platform.platform(),deps=deps,
                cwd=str(Path.cwd()),renderer=renderer,engine=path,locale=os.environ.get('LANG'))


def export_ppt(src,dest):
    """Bound a blocking COM call without terminating a user's existing Office application."""
    limit=remaining(110,4)
    record('PowerPoint.start',timeout_s=round(limit,3))
    task=[sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),str(src.resolve()),str(dest.resolve())]
    try:
        done=subprocess.run(task,check=True,capture_output=True,timeout=limit,encoding='utf8',errors='replace')
        return done.stdout.strip().splitlines()[-1]
    except subprocess.CalledProcessError as err:
        raise RuntimeError('PowerPoint export failed '+err.stderr[-450:]) from err
    except subprocess.TimeoutExpired as err:
        raise TimeoutError('PowerPoint timed out; no certified export') from err
    finally:record('PowerPoint.end')


if __name__=='__main__':
    if len(sys.argv)!=3 or '--help' in sys.argv:
        print('Internal worker: runtime_budget.py local.pptx new.pdf')
        raise SystemExit(0)
    from win32com.client.dynamic import Dispatch
    source,out=map(Path,sys.argv[1:])
    if out.exists():raise FileExistsError(out)
    app=Dispatch('PowerPoint.Application')
    document=app.Presentations.Open(str(source.resolve()),-1,0,0)
    try:
        document.SaveAs(str(out.resolve()),32)
        print('Microsoft PowerPoint '+str(app.Version))
    finally:document.Close()
