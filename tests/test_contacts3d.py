import pytest
from storypipe.contacts3d import requests, DEFAULTS
from storypipe.models3d import layout


def fixture():
    models = {"m": dict(kind="chair", revision="v1", bounds_mm=[400,900,450],
                        surface_mm=[0,440,0])}
    spec = dict(mm=[2000,2400,1900], grid=100, openings=[], eyes=[[1,4,6]],
                models=[dict(id="a", asset="m", prefer_mm=[300,500])])
    return dict(schema="storypipe.room/1", status="draft", spec=spec,
                layout=layout(spec, models), views={"room-0.png":"v"}), models


def test_seat_not_chair_height():
    scene, models = fixture()
    req = requests(scene, models, DEFAULTS)["a"]
    assert req["role"] == "seat" and req["point_mm"] == [500,440,725]
    models["m"]["kind"] = "cabinet"
    assert requests(scene, models, DEFAULTS) == {}


@pytest.mark.parametrize("size", [[True,1,1], [1,2], [1,0,1], [1,2,10001], [1,2,3.5]])
def test_invalid_profile(size):
    with pytest.raises(ValueError):
        requests(*fixture(), dict(DEFAULTS, seat=size))


@pytest.mark.parametrize("case", ["views","schema","status","revision","surface","missing"])
def test_stale(case):
    scene, models = fixture()
    if case == "revision":
        models["m"]["revision"] = "v2"
    elif case == "surface":
        scene["layout"]["instances"]["a"]["surface_mm"][1] = 900
    elif case == "missing":
        models["m"]["surface_mm"] = None
        scene["layout"] = layout(scene["spec"],models)
    else:
        scene[case] = "unknown"
    with pytest.raises(ValueError):
        requests(scene, models, DEFAULTS)
