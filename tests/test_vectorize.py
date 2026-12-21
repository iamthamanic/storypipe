import numpy as np
import pytest
from storypipe.vectorize import component, snap, centre_lines, trace_mask, zhang_suen


def test_connected_crop_and_seed():
    m = np.eye(7, dtype=bool)
    assert component(m, (1, 1), (0, 0, 7, 7)).sum() == 1
    assert list(snap(m, [(0, 0), (6, 6)], 3)) == [(0, 0), (6, 6)]
    for seed in [(0, 2), (-1, 0), (6, 6)]:
        with pytest.raises(ValueError):
            component(m, seed, (0, 0, 6, 6))


def test_thinning_and_path():
    mask = np.zeros((12, 24), dtype=bool)
    mask[4:7, 3:21] = True
    thin = zhang_suen(mask)
    assert 10 < thin.sum() < mask.sum() and np.array_equal(zhang_suen(thin), thin)
    path, = centre_lines(mask, min_len=8, step=4)
    assert path.startswith("M") and " C" in path and "Z" not in path
    assert not centre_lines(mask, min_len=100, step=2)


def test_raster_contour():
    pytest.importorskip("cv2")
    pytest.importorskip("potrace")
    m = np.zeros((32, 32), bool)
    m[6:26, 6:26] = True
    d = trace_mask(m, np.zeros_like(m), closing=1, opening=1, inset=1,
                   contour=dict(up=2, alphamax=1, opttol=.3, blur=1, turdsize=2),
                   lines=dict(min_len=5, step=2))
    assert d["area"] == 396 and not d["lines"] and d["silhouette"][0].endswith(" Z")
