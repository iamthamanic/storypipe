"""Audio mixing, encoding, MP4 verification, and delivery stages."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import numpy as np

from ..audio import loudnorm, measure_loudness, read_mono, write_pcm16
from ..errors import StoryPipeError
from ..render import encode, verify_mp4
from ..util import sha_json, save_json, sha_file


def s_mix(prod):
    if prod.splitscreen:
        from ..splitscreen.pipeline import mix_feature
        with prod.tr.step("mix", "source_edit_stereo", mix_feature) as r:
            meas = mix_feature(prod)
            r["outputs"] = [prod.state["mix"]]
            r["result"] = meas
        return
    tl, fm, ld = prod.state["tl"], prod.project.fmt, prod.project.data["loudness"]
    sfx = [(e["value"], e["start_frame"], prod.library.get(e["value"])["sha256"], float(e.get("intensity", 1.0)))
           for e in tl.get("events", []) if e["channel"] == "sfx"]
    inputs = {"timeline": tl["timeline_sha256"], "wavs": [u["wav_sha256"] for u in prod.state["utts"].values()], "loud": ld,
              **({"sfx": sfx} if sfx else {})}
    key = sha_json(inputs)
    out = prod.out("audio/mix.wav")
    dry = prod.out("audio/dialogue_dry.wav")
    cached = prod.cache / "mix" / f"{key}.wav"
    cached_dry = prod.cache / "mix" / f"{key}_dry.wav"
    with prod.tr.step("mix", "dialogue_mix_loudnorm", loudnorm, inputs={"key": key}, params=ld) as r:
        if cached.is_file() and cached_dry.is_file() and "mix" not in prod.force_stages:
            shutil.copyfile(cached, out)
            shutil.copyfile(cached_dry, dry)
            r["reason"], r["status"] = "cache_hit", "cached"
        else:
            bus = np.zeros(tl["total_samples"], dtype=np.float32)
            for ln in tl["lines"]:
                a, sr = read_mono(Path(prod.state["utts"][ln["line_id"]]["wav"]))
                s = ln["start_sample"]
                bus[s:s + len(a)] += a[: max(0, len(bus) - s)]
            fxbus = np.zeros_like(bus)
            for aid, f0, _h, k in sfx:  # (0.4) sfx bus, placed on the event's start frame
                e, pth = prod.library.resolve(aid)
                a, sr = read_mono(pth)
                if sr != fm["sample_rate"]:
                    raise StoryPipeError("BAD_SFX", f"{aid}: sample rate {sr} != {fm['sample_rate']}", stage="mix")
                g = (10 ** (float(e.get("gain_db", -12.0)) / 20.0)) * k
                s0 = f0 * tl["samples_per_frame"]
                n = max(0, min(len(a), len(fxbus) - s0))
                fxbus[s0:s0 + n] += g * a[:n]
            if sfx:
                bus = bus + fxbus
                prod.state["sfx_bus"] = fxbus
            write_pcm16(dry, bus, fm["sample_rate"])
            tmp = prod.out("audio/mix_norm.wav")
            loudnorm(dry, tmp, ld["target_lufs"], ld["true_peak_db"], ld["lra"], fm["sample_rate"], fm["audio_channels"])
            a, sr = read_mono(tmp)
            a = np.pad(a, (0, max(0, tl["total_samples"] - len(a))))[: tl["total_samples"]]
            write_pcm16(out, a, sr, channels=fm["audio_channels"])
            tmp.unlink()
            cached.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out, cached)
            shutil.copyfile(dry, cached_dry)
            r["reason"] = "forced" if "mix" in prod.force_stages else "cache_miss"
        meas = measure_loudness(out)
        r["outputs"] = [out]
        r["result"] = meas
        if meas["integrated_lufs"] is not None and abs(meas["integrated_lufs"] - ld["target_lufs"]) > 1.0:
            r["warnings"] = [f"integrated loudness {meas['integrated_lufs']} LUFS off target"]
    prod.state["mix"] = out
    prod.state["loudness"] = meas


def s_encode(prod):
    frames = prod.state["frames"]
    key = sha_json({"frames": [p.name for p in frames], "audio": sha_file(prod.state["mix"]), "enc": prod.project.data["encode"],
                    "fmt": prod.project.fmt, "w": prod.W, "encoder": "image2-0.8"})
    out = prod.deliverable("mp4")
    cached = prod.cache / "encode" / f"{key}.mp4"
    with prod.tr.step("encode", "h264_aac_faststart", encode, inputs={"key": key}, params=prod.project.data["encode"]) as r:
        if cached.is_file() and "encode" not in prod.force_stages:
            shutil.copyfile(cached, out)
            r["reason"], r["status"] = "cache_hit", "cached"
        else:
            info = encode(frames, prod.state["mix"], out, prod.project, prod.W, prod.H)
            cached.parent.mkdir(parents=True, exist_ok=True)
            part = cached.with_suffix(f".part{os.getpid()}")
            shutil.copyfile(out, part)
            part.replace(cached)  # atomic: a parallel produce never reads a half-copied MP4
            r["reason"] = "forced" if "encode" in prod.force_stages else "cache_miss"
            r["result"] = {"command": " ".join(info["command"][:6]) + " ...", "frames_in": info["frames_in"]}
        r["outputs"] = [out]
    prod.state["mp4"] = out
    phone = (prod.project.data.get("encode") or {}).get("phone")
    if phone:
        from ..splitscreen.deliver import encode_phone
        pout = prod.deliverable("mp4").with_name(prod.deliverable("mp4").stem + "_phone.mp4")
        with prod.tr.step("encode", "phone_h264_faststart", encode_phone, params=phone) as r:
            info = encode_phone(out, pout, prod.project)
            r["outputs"] = [pout]
            r["result"] = {k: info[k] for k in ("crf", "faststart", "bytes")}
        prod.state["phone_mp4"] = pout


def s_verify(prod):
    tl, fm = prod.state["tl"], prod.project.fmt
    with prod.tr.step("verify", "ffprobe_decode", verify_mp4) as r:
        v = verify_mp4(prod.state["mp4"], {"width": prod.W, "height": prod.H, "fps": fm["delivery_fps"],
                                           "sample_rate": fm["sample_rate"], "duration_s": tl["total_samples"] / tl["sample_rate"]})
        r["result"] = {k: v[k] for k in ("width", "height", "fps", "duration_s", "status")}
        if v["status"] != "pass":
            r["warnings"] = [f"failed checks: {[k for k, ok in v['checks'].items() if not ok]}"]
    save_json(prod.out("verify.json"), v)
    prod.state["verify"] = v


def s_deliver(prod):
    tl = prod.state["tl"]
    fps = tl["fps"]

    def ts(f):
        ms = int(round(f * 1000 / fps))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    with prod.tr.step("deliver", "srt", "storypipe.produce.write_srt") as r:
        srt = prod.deliverable("srt")
        blocks = [f"{i}\n{ts(c['start_frame'])} --> {ts(c['end_frame'])}\n" + "\n".join(c["lines"]) + "\n"
                  for i, c in enumerate(tl["captions"], 1)]
        srt.write_text("\n".join(blocks), encoding="utf-8")
        r["outputs"] = [srt]
    with prod.tr.step("deliver", "thumbnail", "storypipe.produce.thumbnail") as r:
        emph = next((c for c in tl["captions"] if c["emphasis"]), tl["captions"][0])
        f = (emph["start_frame"] + emph["end_frame"] - 1) // 2
        th = prod.deliverable("thumbnail.png")
        shutil.copyfile(prod.state["frames"][f], th)
        r["outputs"] = [th]
        r["result"] = {"frame": f, "caption": " ".join(emph["words"])}
    prod.state["srt"], prod.state["thumb"] = srt, th
