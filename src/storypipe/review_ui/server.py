"""Local HTTP server for the review UI with live edit persistence.

Serves the review HTML and provides a small API for saving/loading
review_edits.json in the run directory.
"""
from __future__ import annotations

import json
import threading
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from typing import Callable

from .edits import ReviewEdits, load_edits, save_edits
from .extract import extract_run_data
from .template import render_html


class ReviewHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the review server."""

    run_dir: Path
    project_root: Path | None
    _run_data: dict | None = None
    _edits: ReviewEdits | None = None

    def log_message(self, format: str, *args) -> None:
        """Suppress default logging."""
        pass

    def _send_response(self, status: int, content_type: str, body: bytes) -> None:
        """Send HTTP response with given status, content type, and body."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, data: dict) -> None:
        """Send JSON response."""
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_response(status, "application/json; charset=utf-8", body)

    def _get_run_data(self) -> dict:
        """Get cached run data or extract fresh."""
        if ReviewHandler._run_data is None:
            ReviewHandler._run_data = extract_run_data(self.run_dir, self.project_root)
        return ReviewHandler._run_data

    def _get_edits(self) -> ReviewEdits:
        """Get cached edits or load from disk."""
        if ReviewHandler._edits is None:
            ReviewHandler._edits = load_edits(self.run_dir)
        return ReviewHandler._edits

    def do_GET(self) -> None:
        """Handle GET requests."""
        if self.path == "/" or self.path == "/index.html":
            # Serve the main review UI
            run_data = self._get_run_data()
            edits = self._get_edits()
            html = render_html(run_data, edits, server_mode=True)
            self._send_response(200, "text/html; charset=utf-8", html.encode("utf-8"))

        elif self.path == "/api/edits":
            # Return current edits
            edits = self._get_edits()
            self._send_json(200, edits.to_dict())

        elif self.path == "/api/run":
            # Return run data
            run_data = self._get_run_data()
            self._send_json(200, run_data)

        elif self.path == "/api/status":
            # Health check
            self._send_json(200, {"status": "ok", "run_dir": str(self.run_dir)})

        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        """Handle POST requests."""
        if self.path == "/api/edits":
            # Save edits to disk
            try:
                content_length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(content_length)
                data = json.loads(body.decode("utf-8"))
                edits = ReviewEdits.from_dict(data)
                save_edits(self.run_dir, edits)
                ReviewHandler._edits = edits
                self._send_json(200, {"status": "ok", "saved": str(self.run_dir / "review_edits.json")})
            except (json.JSONDecodeError, KeyError) as e:
                self._send_json(400, {"error": f"Invalid request: {e}"})
        else:
            self._send_json(404, {"error": "Not found"})

    def do_OPTIONS(self) -> None:
        """Handle CORS preflight requests."""
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def _make_handler(run_dir: Path, project_root: Path | None) -> type[ReviewHandler]:
    """Create a handler class with run_dir bound."""

    class BoundHandler(ReviewHandler):
        pass

    BoundHandler.run_dir = run_dir
    BoundHandler.project_root = project_root
    BoundHandler._run_data = None
    BoundHandler._edits = None
    return BoundHandler


def serve_run(
    run_dir: Path,
    project_root: Path | None = None,
    port: int = 8787,
    open_browser: bool = True,
    on_ready: Callable[[str], None] | None = None,
) -> dict:
    """Start the review server for a run directory.

    Args:
        run_dir: Path to the run directory
        project_root: Optional path to project root for library access
        port: Port to serve on (default 8787)
        open_browser: Whether to open browser automatically
        on_ready: Optional callback when server is ready, receives URL

    Returns:
        Dictionary with server info (url, port, run_dir).
    """
    run_dir = Path(run_dir)
    handler_class = _make_handler(run_dir, project_root)

    # Find available port
    for p in range(port, port + 100):
        try:
            server = HTTPServer(("127.0.0.1", p), handler_class)
            port = p
            break
        except OSError:
            continue
    else:
        raise RuntimeError(f"Could not find available port in range {port}-{port+99}")

    url = f"http://127.0.0.1:{port}/"

    if on_ready:
        on_ready(url)

    if open_browser:
        # Open browser in background thread to not block server start
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    info = {
        "status": "serving",
        "url": url,
        "port": port,
        "run_dir": str(run_dir),
        "edits_file": str(run_dir / "review_edits.json"),
    }

    print(f"StoryPipe Review Server running at {url}")
    print(f"Serving run: {run_dir}")
    print(f"Edits saved to: {run_dir / 'review_edits.json'}")
    print("Press Ctrl+C to stop")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped")

    return info
