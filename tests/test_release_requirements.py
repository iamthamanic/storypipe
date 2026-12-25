import pytest
from storypipe.preflight import release_requirements

def test_policy_is_explicit_and_never_approves_assets():
    rows=[dict(status='present',kind=k,requirement=k+'/x',requested='x',
               asset_id=None,reason="renderer capability 'x' available") for k in ['camera','pose','costume']]
    assert len(release_requirements(rows)['outstanding'])==3
    assert release_requirements(rows,'verified_availability')['outstanding']==[]
    for override in [dict(status='missing'),dict(status='blocked'),dict(kind='voice'),
                     dict(status='compatible'),dict(asset_id='art'),dict(reason='')]:
        assert release_requirements([dict(rows[0],**override)],'verified_availability')['outstanding']
    assert all(r['status']=='present' for r in rows)
    with pytest.raises(ValueError):
        release_requirements(rows,'auto')
