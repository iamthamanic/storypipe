"""Coverage constants, figure alpha/states, and on-target share metrics."""
from __future__ import annotations


KINDS = ["gesture", "pose", "expression", "look", "movement", "prop", "camera", "effect", "sound", "static", "other"]
DECLARED = ["static", "not_implemented"]
# (0.8.1) view is a visual channel (head/body drawing swap) — must be counterfactual-checked.
# contact is diagnostic / constraint metadata by default (see contact_role); not a pixel channel.
VISUAL_CHANNELS = {"pose", "body", "hand", "expression", "camera_zoom", "effect", "prop", "look", "clip", "cut", "view"}
AUDIO_CHANNELS = {"sfx"}  # (0.4) verified by an audibility check instead of a pixel diff
DIAGNOSTIC_CHANNELS = {"contact"}  # measured by animqa contact_checks; not counterfactual visibility
CHECKED_CHANNELS = VISUAL_CHANNELS | AUDIO_CHANNELS
CUT_INDEX_BASE = 1000  # (0.4) cuts inside a line are checked like events with index 1000 + cut number
# (0.5) which event channels can realise an action kind / component
KIND_CHANNELS = {"expression": {"expression"}, "gesture": {"pose", "hand", "clip", "body"}, "pose": {"pose", "clip", "body"},
                 "look": {"look"}, "movement": {"body", "pose", "clip", "prop", "view"}, "prop": {"prop", "hand", "pose", "clip"},
                 "camera": {"camera_zoom", "cut"}, "effect": {"effect"}, "sound": {"sfx"}, "hand": {"hand", "pose", "clip"},
                 "body": {"body", "pose", "clip"}, "view": {"view"}}
HUMAN_STAGES = ("recognizable", "staged_correctly", "artistic_review", "final_approval")
ON_TARGET_MIN = 0.5


def figure_alpha(layers: dict, iid: str, w: int = 216, h: int = 384):
    """(0.5.1) boolean mask of the pixels actor iid covers in a composed frame (compose_svg layers_out): its figure cut from
    the frame (compose.figure_svg) rasterised on a transparent canvas; alpha > 0, so black figure pixels are geometry."""
    import io

    import cairosvg
    import numpy as np
    from PIL import Image

    from ..compose import figure_svg

    svg = figure_svg(layers, iid)
    if svg is None:
        return np.zeros((h, w), dtype=bool)
    png = cairosvg.svg2png(bytestring=svg, output_width=w, output_height=h)
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))[..., 3] > 0


def figure_states(target: str, frames, boxes_of, frame_w: int, frame_h: int, w: int = 216, h: int = 384):
    """(0.5.1) [(target alpha, [alphas of the actors drawn in front of it that can overlap it])] per compared frame for
    figure_on_target_share, plus the number of figure rasters. frames: dicts with "layers" (compose_svg layers_out);
    boxes_of(frame) -> on-screen body boxes. An actor in front is rasterised only when its posed box meets the target's mask."""
    import numpy as np

    out, n = [], 0
    for f in frames:
        lay = f["layers"]
        tm = figure_alpha(lay, target, w, h)
        n += 1
        front = []
        order = lay.get("order") or []
        later = order[order.index(target) + 1:] if target in order else []
        if later and tm.any():
            boxes = boxes_of(f)
            ys, xs = np.nonzero(tm)
            kx, ky = w / frame_w, h / frame_h
            for o in later:
                b = boxes.get(o)
                if not b:
                    continue
                mx, my = 0.15 * (b[2] - b[0]), 0.15 * (b[3] - b[1])  # same margin as the box check: props/outfits overhang
                if (b[0] - mx) * kx <= xs.max() + 1 and (b[2] + mx) * kx >= xs.min() - 1 and (b[1] - my) * ky <= ys.max() + 1 \
                        and (b[3] + my) * ky >= ys.min() - 1:
                    front.append(figure_alpha(lay, o, w, h))
                    n += 1
        out.append((tm, front))
    return out, n


def figure_on_target_share(d, states: list, dilate: int = 2):
    """(0.5.1) share of the changed pixels that lie on the target's visible figure in either compared state.

    ``states`` = [(target_alpha, [alpha of every actor drawn in front of the target]), ...] for the event frame and the
    counterfactual frame, all boolean masks at the raster size of ``d``. Alpha comes from the actor rendered alone on a
    transparent canvas, so dark or black figure pixels count as geometry. Where the target is covered by a later actor it does
    not own the pixel; where it moved away (background revealed) the counterfactual state still owns it. Dilated by
    ``dilate`` px for anti-aliased outlines. Returns None when nothing changed."""
    import numpy as np

    ch = d > 12
    n = int(ch.sum())
    if n == 0:
        return None
    region = np.zeros(ch.shape, dtype=bool)
    for tgt, front in states:
        if tgt is None:
            continue
        vis = tgt.copy()
        for o in front:
            vis &= ~o
        region |= vis
    for _ in range(dilate):
        g = region.copy()
        g[1:, :] |= region[:-1, :]; g[:-1, :] |= region[1:, :]; g[:, 1:] |= region[:, :-1]; g[:, :-1] |= region[:, 1:]
        region = g
    return float((ch & region).sum()) / n


def exclusive_on_target_share(d, boxes: dict, target: str, frame_w: int, frame_h: int, margin: float = 0.15):
    """Share of changed pixels exclusively assigned to ``target``'s on-screen box (+margin).

    Fallback for correct_target when the figure masks cannot be rendered (see figure_on_target_share). Changed pixels that fall in overlapping actor
    boxes are contested and do not count toward a PASS. A change dominated by another actor yields a
    share below ``ON_TARGET_MIN``. Returns None when there is no change or no target box.
    ``d`` is an absolute-diff raster (int16); ``boxes`` maps instance_id -> [x0,y0,x1,y1] in frame space.
    """
    import numpy as np

    box = boxes.get(target)
    ch = d > 12
    n = int(ch.sum())
    if not box or n == 0:
        return None
    h, w = ch.shape
    kx, ky = w / frame_w, h / frame_h

    def _box_mask(b):
        m = np.zeros((h, w), dtype=bool)
        if not b:
            return m
        bw, bh = b[2] - b[0], b[3] - b[1]
        x0, x1 = int(max(0, (b[0] - margin * bw) * kx)), int(min(w, (b[2] + margin * bw) * kx + 1))
        y0, y1 = int(max(0, (b[1] - margin * bh) * ky)), int(min(h, (b[3] + margin * bh) * ky + 1))
        m[y0:y1, x0:x1] = True
        return m

    masks = {iid: _box_mask(b) for iid, b in boxes.items()}
    tgt_m = masks.get(target)
    if tgt_m is None:
        return None
    others = [m for iid, m in masks.items() if iid != target]
    overlap = np.zeros_like(ch) if not others else np.logical_or.reduce(others)
    exclusive = ch & tgt_m & ~overlap
    contested = ch & tgt_m & overlap
    exclusive_n = int(exclusive.sum())
    if exclusive_n == 0:
        return min(float(contested.sum()) / n, ON_TARGET_MIN - 1e-6) if contested.any() else 0.0
    other_ex = max((int((ch & m & ~tgt_m).sum()) for iid, m in masks.items() if iid != target), default=0)
    share = exclusive_n / n
    if other_ex > exclusive_n:
        return min(share, ON_TARGET_MIN - 1e-6)
    return share
