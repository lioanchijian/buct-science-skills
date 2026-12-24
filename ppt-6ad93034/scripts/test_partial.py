"""Synthetic partial-rejection, notes guard and package fidelity tests."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B test_partial.py [NEW_FOLDER]')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
from demo import fixture
from edit import *


def smoke(d):
    planfile = fixture(d)
    build(planfile, d / 'v1', True)
    base = d / 'v1/talk.pptx'
    p = Presentation(base)
    plan = read(planfile)
    for i, page in enumerate(plan['pages'], 1):
        page['page'] = i
        del page['notes']
    plan.update(start=str(base), sha256=digest(base), changes=['Accept valid edit, reject stale ones'])
    sl = p.slides[0]
    plan['pages'][0]['notes'] = 'Keep this sentence about repeatability.'
    plan['pages'][0]['notes_before'] = 'Compare the two durations'
    plan['pages'][0]['ops'] = [
        dict(op='text', id=sl.shapes.title.shape_id, before='One observed run',
             after='One observed trial', why='Match legend'),
        dict(op='text', id=sl.shapes.title.shape_id, before='stale text', after='X', why='Wrong old value'),
        dict(op='text', id=9999, before='x', after='y', why='Missing object')]
    plan['pages'][1]['notes'] = 'Attempt to overwrite notes.'
    plan['pages'][1]['notes_before'] = 'text that is not in the notes'
    write(d / 'edit.json', plan)
    meta = revise(d / 'edit.json', d / 'v2', True)
    assert meta['touched_pages'] == [1] and len(meta['rejected']) == 3, meta['rejected']
    assert any('Rejected edits' in f for f in meta['flags'])
    fid = meta['fidelity']
    assert fid['only_touched_changed'] and not fid['protected_changed'] and not fid['unknown_slide_parts']
    assert 2 in fid['untouched_pages_byte_identical']
    assert fid['changed_slides'] == [1] and fid['changed_notes_slides'] == [1], fid
    out = Presentation(d / 'v2/talk.pptx')
    assert out.slides[0].shapes.title.text == 'One observed trial'
    assert 'Keep this sentence' in notes(out.slides[0])
    assert notes(out.slides[1]) == notes(p.slides[1]), 'rejected notes guard must leave original'
    assert read(d / 'v2/pages.json')[0]['issues'] and any('Rejected' in x for x in read(d / 'v2/pages.json')[0]['issues'])
    print('PASS partial edit keeps valid ops, records rejected ops, guards stale notes and proves untouched parts')


if __name__ == '__main__':
    if len(sys.argv) > 1:
        d = Path(sys.argv[1])
        d.mkdir(parents=True, exist_ok=False)
        smoke(d.resolve())
    else:
        with tempfile.TemporaryDirectory() as t:
            smoke(Path(t))
