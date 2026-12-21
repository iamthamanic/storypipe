"""Regression tests for timed, screen-attached raster props."""
import xml.etree.ElementTree as ET
import pytest
from storypipe.compose import compose_svg
from storypipe.interact import prop_states
from test_v03 import _ctx, _shot, _state, add_puppet
from test_v080 import _patch, _png


@pytest.mark.parametrize('relative', [True, False])
def test_screen_toggle(project, relative):
    add_puppet(project)
    for i in range(2):
        _png(project / 'library' / f'box{i}.png', (8, 8), (255*i, 0, 0, 255))
    spec = {'raster': ['box0.png','box1.png'], 'start_on_show': relative}
    _patch(project, lambda m: m['props'].update(box={'views': {'front': spec}}))
    pr, lib = _ctx(project)
    sh = dict(_shot(), block_id='B', props=[dict(asset_id='prop/box/front', requested='box',
              prop_id='panel', layout=dict(attach='screen', at=[0,0]))])
    tl = dict(shots=[dict(shot_id='S', start_frame=0)], events=[
        dict(shot_id='S', channel='prop', target='panel', start_frame=f, value=v)
        for f,v in [(1,'hide'), (5,'show'), (7,'hide'), (9,'show')]])
    def render(f):
        ps = prop_states(tl, {'shots':[sh]}, sh, f, None)
        svg = compose_svg(sh, dict(_state(), frame=f, props=ps), dict(zoom=1,tx=0,ty=0), pr, lib)
        return [i.get('href') for i in ET.fromstring(svg).iter('{http://www.w3.org/2000/svg}image')]
    assert len(render(0)) == len(render(5)) == 1
    assert render(1) == render(4) == render(7) == []
    assert (render(0) == render(5)) == relative
    assert render(5) != render(6)
    assert render(9) == render(5)
