"""Tests for the review_ui package: data extraction, HTML export, edits persistence, and CLI."""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def mock_run(tmp_path):
    """Create a minimal mock run directory for testing."""
    run_dir = tmp_path / "runs" / "T01" / "R001"
    run_dir.mkdir(parents=True)

    # Create minimal trace.jsonl
    (run_dir / "trace.jsonl").write_text(
        '{"kind":"run_start","run_id":"R001","utc":"2024-01-01T00:00:00Z"}\n'
        '{"kind":"run_end","status":"ok","utc":"2024-01-01T00:01:00Z"}\n'
    )

    # Create timeline.json
    timeline = {
        "fps": 12,
        "sample_rate": 48000,
        "total_frames": 120,
        "total_samples": 480000,
        "black_from_frame": 120,
        "shots": [
            {"shot_id": "S1", "line_id": "L1", "start_frame": 0, "end_frame": 60},
            {"shot_id": "S2", "line_id": "L2", "start_frame": 60, "end_frame": 120},
        ],
        "lines": [
            {"line_id": "L1", "shot_id": "S1", "speaker": "HOST", "start_frame": 0, "end_frame": 60,
             "start_sample": 0, "end_sample": 240000, "mouth_cues": []},
            {"line_id": "L2", "shot_id": "S2", "speaker": "GUEST", "start_frame": 60, "end_frame": 120,
             "start_sample": 240000, "end_sample": 480000, "mouth_cues": []},
        ],
        "events": [
            {"shot_id": "S1", "channel": "expression", "target": "h", "value": "happy",
             "start_frame": 10, "end_frame": 30, "index": 0},
        ],
        "captions": [
            {"line_id": "L1", "words": ["Hello", "there"], "start_frame": 5, "end_frame": 55},
        ],
    }
    (run_dir / "timeline.json").write_text(json.dumps(timeline))

    # Create plan.json
    plan = {
        "episode_id": "T01",
        "cast": {"HOST": {"rig": "vlad"}, "GUEST": {"rig": "bob"}},
        "blocks": [{
            "id": "B1",
            "background": {"id": "room", "view": "front"},
            "actors": [
                {"id": "h", "role": "HOST", "instance_id": "h", "view": "front", "expression": "neutral", "rig": "vlad"},
                {"id": "g", "role": "GUEST", "instance_id": "g", "view": "front", "expression": "neutral", "rig": "bob"},
            ],
            "props": [{"id": "cup", "view": "front"}],
            "shots": [
                {"id": "S1", "line_id": "L1", "camera": "wide", "actors": [
                    {"instance_id": "h", "role": "HOST", "view": "front", "expression": "neutral", "rig": "vlad"}
                ]},
                {"id": "S2", "line_id": "L2", "camera": "cu", "actors": [
                    {"instance_id": "g", "role": "GUEST", "view": "front", "expression": "neutral", "rig": "bob"}
                ]},
            ],
        }],
        "shots": [
            {"shot_id": "S1", "line_id": "L1", "camera": "wide", "actors": [
                {"instance_id": "h", "role": "HOST", "view": "front", "expression": "neutral", "rig": "vlad"}
            ]},
            {"shot_id": "S2", "line_id": "L2", "camera": "cu", "actors": [
                {"instance_id": "g", "role": "GUEST", "view": "front", "expression": "neutral", "rig": "bob"}
            ]},
        ],
    }
    (run_dir / "plan.json").write_text(json.dumps(plan))

    # Create utterances.json
    utterances = {
        "utterances": {
            "L1": {"text": "Hello there.", "line_id": "L1"},
            "L2": {"text": "BOOM!", "line_id": "L2"},
        }
    }
    (run_dir / "utterances.json").write_text(json.dumps(utterances))

    # Create provenance.json
    prov = {"run_id": "R001", "language": "en"}
    (run_dir / "provenance.json").write_text(json.dumps(prov))

    # Create environment.json
    env = {"storypipe_version": "0.9.0"}
    (run_dir / "environment.json").write_text(json.dumps(env))

    return run_dir


class TestExtract:
    """Tests for run data extraction."""

    def test_extract_run_data_basic(self, mock_run):
        """Test basic run data extraction."""
        from storypipe.review_ui import extract_run_data

        data = extract_run_data(mock_run)

        assert data["run_id"] == "R001"
        assert data["episode_id"] == "T01"
        assert data["timeline"]["fps"] == 12
        assert data["timeline"]["total_frames"] == 120

    def test_extract_voice_tracks(self, mock_run):
        """Test voice track extraction."""
        from storypipe.review_ui import extract_run_data

        data = extract_run_data(mock_run)

        assert len(data["voice_tracks"]) == 2
        roles = {t["role"] for t in data["voice_tracks"]}
        assert "HOST" in roles
        assert "GUEST" in roles

    def test_extract_character_tracks(self, mock_run):
        """Test character track extraction."""
        from storypipe.review_ui import extract_run_data

        data = extract_run_data(mock_run)

        # Should have character tracks
        assert "character_tracks" in data

    def test_extract_events(self, mock_run):
        """Test event extraction."""
        from storypipe.review_ui import extract_run_data

        data = extract_run_data(mock_run)

        assert len(data["events"]) == 1
        assert data["events"][0]["channel"] == "expression"
        assert data["events"][0]["value"] == "happy"

    def test_extract_missing_run(self, tmp_path):
        """Test error on missing run directory."""
        from storypipe.review_ui import extract_run_data
        from storypipe.errors import StoryPipeError

        with pytest.raises(StoryPipeError) as exc_info:
            extract_run_data(tmp_path / "nonexistent")

        assert exc_info.value.code == "NO_RUN"


class TestEdits:
    """Tests for review_edits.json handling."""

    def test_create_empty_edits(self):
        """Test creating empty ReviewEdits."""
        from storypipe.review_ui import ReviewEdits

        edits = ReviewEdits(run_id="R001")

        assert edits.run_id == "R001"
        assert len(edits.comments) == 0

    def test_add_comment(self):
        """Test adding a comment."""
        from storypipe.review_ui import ReviewEdits
        from storypipe.review_ui.edits import StoryPipeAddress

        edits = ReviewEdits(run_id="R001")
        addr = StoryPipeAddress(shot_id="S1", actor_id="h", time_s=1.5)
        comment = edits.add_comment(addr, "Fix the expression here", author="reviewer")

        assert len(edits.comments) == 1
        assert comment.text == "Fix the expression here"
        assert comment.address.shot_id == "S1"
        assert comment.status == "open"

    def test_update_comment(self):
        """Test updating a comment."""
        from storypipe.review_ui import ReviewEdits
        from storypipe.review_ui.edits import StoryPipeAddress

        edits = ReviewEdits(run_id="R001")
        addr = StoryPipeAddress(shot_id="S1")
        comment = edits.add_comment(addr, "Original text")

        edits.update_comment(comment.id, text="Updated text", status="resolved")

        assert edits.comments[0].text == "Updated text"
        assert edits.comments[0].status == "resolved"

    def test_delete_comment(self):
        """Test deleting a comment."""
        from storypipe.review_ui import ReviewEdits
        from storypipe.review_ui.edits import StoryPipeAddress

        edits = ReviewEdits(run_id="R001")
        addr = StoryPipeAddress(shot_id="S1")
        comment = edits.add_comment(addr, "To delete")

        assert len(edits.comments) == 1
        edits.delete_comment(comment.id)
        assert len(edits.comments) == 0

    def test_load_save_edits(self, mock_run):
        """Test loading and saving edits."""
        from storypipe.review_ui import ReviewEdits, load_edits, save_edits
        from storypipe.review_ui.edits import StoryPipeAddress

        # Save edits
        edits = ReviewEdits(run_id="R001")
        addr = StoryPipeAddress(shot_id="S1", time_s=2.5)
        edits.add_comment(addr, "Test comment")
        save_edits(mock_run, edits)

        # Verify file exists
        edits_path = mock_run / "review_edits.json"
        assert edits_path.is_file()

        # Load and verify
        loaded = load_edits(mock_run)
        assert len(loaded.comments) == 1
        assert loaded.comments[0].text == "Test comment"

    def test_to_agent_format(self):
        """Test export to agent-friendly format."""
        from storypipe.review_ui import ReviewEdits
        from storypipe.review_ui.edits import StoryPipeAddress

        edits = ReviewEdits(run_id="R001")
        edits.add_comment(StoryPipeAddress(shot_id="S1", time_s=1.0), "Issue 1")
        edits.add_comment(StoryPipeAddress(shot_id="S2", actor_id="h"), "Issue 2")

        export = edits.to_agent_format()
        data = json.loads(export)

        assert data["review_feedback"]["run_id"] == "R001"
        assert data["review_feedback"]["open_comments"] == 2
        assert len(data["review_feedback"]["items"]) == 2

    def test_address_to_string(self):
        """Test StoryPipeAddress string conversion."""
        from storypipe.review_ui.edits import StoryPipeAddress

        addr = StoryPipeAddress(shot_id="S1", actor_id="h", animation_channel="expression", time_s=2.5)
        result = addr.to_string()

        assert "shot:S1" in result
        assert "actor:h" in result
        assert "anim:expression" in result
        assert "@ 2.50s" in result


class TestTemplate:
    """Tests for HTML template generation."""

    def test_render_html(self, mock_run):
        """Test HTML rendering."""
        from storypipe.review_ui import extract_run_data, render_html

        data = extract_run_data(mock_run)
        html = render_html(data)

        assert "<!DOCTYPE html>" in html
        assert "StoryPipe Review" in html
        assert "R001" in html
        assert "</html>" in html

    def test_render_html_with_edits(self, mock_run):
        """Test HTML rendering with existing edits."""
        from storypipe.review_ui import extract_run_data, render_html, ReviewEdits
        from storypipe.review_ui.edits import StoryPipeAddress

        data = extract_run_data(mock_run)
        edits = ReviewEdits(run_id="R001")
        edits.add_comment(StoryPipeAddress(shot_id="S1"), "Test comment")

        html = render_html(data, edits)

        assert "Test comment" in html

    def test_render_html_server_mode(self, mock_run):
        """Test HTML rendering in server mode."""
        from storypipe.review_ui import extract_run_data, render_html

        data = extract_run_data(mock_run)
        html = render_html(data, server_mode=True)

        assert "SERVER_MODE = true" in html

    def test_render_html_export_mode(self, mock_run):
        """Test HTML rendering in export mode."""
        from storypipe.review_ui import extract_run_data, render_html

        data = extract_run_data(mock_run)
        html = render_html(data, server_mode=False)

        assert "SERVER_MODE = false" in html


class TestCLI:
    """Tests for CLI handlers."""

    def test_review_export(self, mock_run, tmp_path, monkeypatch):
        """Test review export CLI handler."""
        import argparse
        from storypipe.review_ui import cmd_review_export

        out_file = tmp_path / "review.html"
        args = argparse.Namespace(
            cmd="review",
            review_cmd="export",
            run=str(mock_run),
            out=str(out_file),
            json=False,
            project=".",
        )

        result = cmd_review_export(args)

        assert result == 0
        assert out_file.is_file()
        content = out_file.read_text()
        assert "<!DOCTYPE html>" in content
        assert "StoryPipe Review" in content

    def test_review_export_json_output(self, mock_run, tmp_path, capsys):
        """Test review export with JSON output."""
        import argparse
        from storypipe.review_ui import cmd_review_export

        out_file = tmp_path / "review.html"
        args = argparse.Namespace(
            cmd="review",
            review_cmd="export",
            run=str(mock_run),
            out=str(out_file),
            json=True,
            project=".",
        )

        result = cmd_review_export(args)
        captured = capsys.readouterr()
        output = json.loads(captured.out)

        assert result == 0
        assert output["status"] == "ok"
        assert output["output"] == str(out_file)

    def test_review_serve_json_mode(self, mock_run, capsys):
        """Test review serve in JSON mode (non-blocking check)."""
        import argparse
        from storypipe.review_ui import cmd_review_serve

        args = argparse.Namespace(
            cmd="review",
            review_cmd="serve",
            run=str(mock_run),
            port=8787,
            no_browser=True,
            json=True,
            project=".",
        )

        result = cmd_review_serve(args)
        captured = capsys.readouterr()
        output = json.loads(captured.out)

        assert result == 0
        assert output["status"] == "ok"
        assert "url" in output


class TestIntegration:
    """Integration tests for the full workflow."""

    def test_export_contains_all_tracks(self, mock_run, tmp_path):
        """Test that exported HTML contains all expected tracks."""
        from storypipe.review_ui import extract_run_data, render_html

        data = extract_run_data(mock_run)
        html = render_html(data)

        # Check for voice tracks
        assert "voice_tracks" in html
        # Check for character tracks
        assert "character_tracks" in html
        # Check for events
        assert "events" in html

    def test_comment_round_trip(self, mock_run):
        """Test adding comments and exporting for agent."""
        from storypipe.review_ui import ReviewEdits, load_edits, save_edits
        from storypipe.review_ui.edits import StoryPipeAddress

        # Add comments
        edits = ReviewEdits(run_id="R001")
        edits.add_comment(
            StoryPipeAddress(shot_id="S1", actor_id="h", time_s=1.5),
            "Expression needs to be more subtle"
        )
        edits.add_comment(
            StoryPipeAddress(shot_id="S2", animation_channel="camera_zoom"),
            "Zoom in too fast"
        )
        save_edits(mock_run, edits)

        # Reload and verify
        loaded = load_edits(mock_run)
        export = loaded.to_agent_format()
        data = json.loads(export)

        assert data["review_feedback"]["open_comments"] == 2
        items = data["review_feedback"]["items"]
        assert any("Expression" in i["comment"] for i in items)
        assert any("Zoom" in i["comment"] for i in items)
