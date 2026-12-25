"""Tests for the lazy ``storypipe clip`` bridge to ``podclip`` (Option A)."""
from __future__ import annotations

import json
import stat
import sys
import types
from pathlib import Path

from storypipe import cli, clip_bridge


def test_help_lists_clip_subcommand():
    help_text = cli.build_parser().format_help()
    assert "clip" in help_text


def test_clip_status_json_unavailable(monkeypatch, capsys):
    monkeypatch.delenv("PODCLIP_BIN", raising=False)
    monkeypatch.setattr(clip_bridge.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(clip_bridge.shutil, "which", lambda name: None)

    rc = cli.main(["clip", "--status", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["command"] == "clip"
    assert payload["bridge"]["available"] is False
    assert payload["bridge"]["mode"] is None
    assert payload["bridge"]["location"] is None


def test_clip_forwards_verbatim_to_python_module(monkeypatch):
    seen: list[list[str]] = []
    fake_mod = types.ModuleType("podclip.cli")

    def fake_main(argv=None):
        seen.append(list(argv or []))
        return 0

    fake_mod.main = fake_main
    monkeypatch.delenv("PODCLIP_BIN", raising=False)
    monkeypatch.setattr(
        clip_bridge,
        "find_podclip",
        lambda: {"available": True, "mode": "python", "version": "0.1.0", "location": "fake", "install_hint": ""},
    )
    monkeypatch.setitem(sys.modules, "podclip.cli", fake_mod)

    assert cli.main(["clip", "analyze", "--help"]) == 0
    assert cli.main(["clip", "export", "--mode", "storypipe", "--storypipe-mode", "splitscreen"]) == 0
    assert seen == [
        ["analyze", "--help"],
        ["export", "--mode", "storypipe", "--storypipe-mode", "splitscreen"],
    ]


def test_clip_propagates_agent_pending_exit_code_2(monkeypatch):
    fake_mod = types.ModuleType("podclip.cli")
    fake_mod.main = lambda argv=None: 2
    monkeypatch.setattr(
        clip_bridge,
        "find_podclip",
        lambda: {"available": True, "mode": "python", "version": "0.1.0", "location": "fake", "install_hint": ""},
    )
    monkeypatch.setitem(sys.modules, "podclip.cli", fake_mod)

    assert cli.main(["clip", "analyze", "ep.mp4", "--llm-mode", "agent"]) == 2


def test_clip_delegates_to_podclip_bin(tmp_path: Path, monkeypatch):
    out_file = tmp_path / "args.json"
    fake_bin = tmp_path / "podclip"
    fake_bin.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        f"open({str(out_file)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        "raise SystemExit(7)\n",
        encoding="utf-8",
    )
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PODCLIP_BIN", str(fake_bin))

    rc = cli.main(["clip", "export", "--storypipe-mode", "cartoon"])
    assert rc == 7
    assert json.loads(out_file.read_text(encoding="utf-8")) == ["export", "--storypipe-mode", "cartoon"]


def test_clip_missing_fails_closed(monkeypatch, capsys):
    monkeypatch.delenv("PODCLIP_BIN", raising=False)
    monkeypatch.setattr(clip_bridge.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(clip_bridge.shutil, "which", lambda name: None)

    rc = cli.main(["clip", "analyze", "ep.mp4"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "PODCLIP_MISSING" in err


def test_clip_missing_json_envelope(monkeypatch, capsys):
    monkeypatch.delenv("PODCLIP_BIN", raising=False)
    monkeypatch.setattr(clip_bridge.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(clip_bridge.shutil, "which", lambda name: None)

    rc = cli.main(["clip", "analyze", "--json"])
    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "PODCLIP_MISSING"


def test_produce_does_not_import_podclip_or_clip_bridge():
    produce_dir = Path(__file__).resolve().parents[1] / "src/storypipe/produce"
    produce_src = "\n".join(p.read_text(encoding="utf-8") for p in sorted(produce_dir.glob("*.py")))
    assert "podclip" not in produce_src
    assert "clip_bridge" not in produce_src


def test_doctor_reports_optional_podclip(monkeypatch, capsys):
    monkeypatch.delenv("PODCLIP_BIN", raising=False)
    monkeypatch.setattr(
        clip_bridge,
        "find_podclip",
        lambda: {"available": False, "mode": None, "version": None, "location": None, "install_hint": ""},
    )
    cli.main(["doctor", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert "podclip" in payload["optional"]
    assert payload["optional"]["podclip"] is None
