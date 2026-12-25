"""Separate lexical matches from measurement correspondence."""
import sys
if __name__=='__main__':
    sys.dont_write_bytecode=True
    if any(x in ('--help','-h') for x in sys.argv[1:]):
        print('Usage: python -B check_units.py')
        print(__doc__ or 'Run the local regression checks.')
        raise SystemExit(0)
from claim_check import inspect_page


def check(text,quote):
    return inspect_page(dict(shapes=[],claim=text,notes='',sources=[
        dict(file='demo',loc='L1',quote=quote,quote_check='matched')]))[0]


if __name__=='__main__':
    assert check('5.2 mg/L','5.2 g/L')['unit_review']=='unit_mismatch'
    assert check('23 ms','23 s')['state']=='check_context'
    assert check('23 ms','23.0 ms')['state']=='quote_token'
    assert check('3.1 µg/mL','3.10 μg / mL')['state']=='quote_token'
    assert check('1.25 mg','1.25')['unit_review']=='unit_not_in_quote'
    assert check('p<0.05','p=0.05')['state']=='unlinked'
    assert check('p≤0.05','p<=0.050')['state']=='quote_token'
    print('PASS explicit unit mismatches, compatible notation, missing unit and comparator')
