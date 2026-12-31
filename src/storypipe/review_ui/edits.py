"""Review edits schema and persistence: load/save comments and edit intents.

The review_edits.json file stores all user comments and feedback with exact
StoryPipe addresses for unambiguous agent communication.
"""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class StoryPipeAddress:
    """Exact address for a StoryPipe element (shot, actor, part, event, time).

    Format: shot:<id> / actor:<id> / part:<id> / anim:<channel> @ <time>s
    """
    shot_id: str | None = None
    actor_id: str | None = None
    part_id: str | None = None
    animation_channel: str | None = None
    event_index: int | None = None
    frame: int | None = None
    time_s: float | None = None
    track_type: str | None = None  # voice | character | prop | background | event

    def to_string(self) -> str:
        """Convert to human-readable string format."""
        parts = []
        if self.shot_id:
            parts.append(f"shot:{self.shot_id}")
        if self.actor_id:
            parts.append(f"actor:{self.actor_id}")
        if self.part_id:
            parts.append(f"part:{self.part_id}")
        if self.animation_channel:
            parts.append(f"anim:{self.animation_channel}")
        if self.event_index is not None:
            parts.append(f"#idx:{self.event_index}")
        addr = " / ".join(parts) if parts else "global"
        if self.time_s is not None:
            addr += f" @ {self.time_s:.2f}s"
        elif self.frame is not None:
            addr += f" @ frame:{self.frame}"
        return addr

    @classmethod
    def from_dict(cls, d: dict) -> "StoryPipeAddress":
        """Create from dictionary."""
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_dict(self) -> dict:
        """Convert to dictionary, omitting None values."""
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class Comment:
    """A single comment on a StoryPipe element."""
    id: str
    address: StoryPipeAddress
    text: str
    status: str = "open"  # open | resolved | wontfix
    created_utc: str = ""
    author: str = "reviewer"

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "address": self.address.to_dict(),
            "text": self.text,
            "status": self.status,
            "created_utc": self.created_utc,
            "author": self.author,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Comment":
        """Create from dictionary."""
        return cls(
            id=d["id"],
            address=StoryPipeAddress.from_dict(d.get("address", {})),
            text=d["text"],
            status=d.get("status", "open"),
            created_utc=d.get("created_utc", ""),
            author=d.get("author", "reviewer"),
        )


@dataclass
class ReviewEdits:
    """Container for all review edits in a run."""
    schema_version: str = "1.0"
    run_id: str = ""
    created_utc: str = ""
    updated_utc: str = ""
    comments: list[Comment] = field(default_factory=list)

    def add_comment(
        self,
        address: StoryPipeAddress,
        text: str,
        author: str = "reviewer",
        status: str = "open",
    ) -> Comment:
        """Add a new comment and return it."""
        comment = Comment(
            id=f"C{secrets.token_hex(4)}",
            address=address,
            text=text,
            status=status,
            created_utc=datetime.now(timezone.utc).isoformat(),
            author=author,
        )
        self.comments.append(comment)
        self.updated_utc = datetime.now(timezone.utc).isoformat()
        return comment

    def update_comment(self, comment_id: str, text: str | None = None, status: str | None = None) -> bool:
        """Update an existing comment. Returns True if found and updated."""
        for c in self.comments:
            if c.id == comment_id:
                if text is not None:
                    c.text = text
                if status is not None:
                    c.status = status
                self.updated_utc = datetime.now(timezone.utc).isoformat()
                return True
        return False

    def delete_comment(self, comment_id: str) -> bool:
        """Delete a comment by ID. Returns True if found and deleted."""
        for i, c in enumerate(self.comments):
            if c.id == comment_id:
                del self.comments[i]
                self.updated_utc = datetime.now(timezone.utc).isoformat()
                return True
        return False

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "created_utc": self.created_utc,
            "updated_utc": self.updated_utc,
            "comments": [c.to_dict() for c in self.comments],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ReviewEdits":
        """Create from dictionary."""
        edits = cls(
            schema_version=d.get("schema_version", "1.0"),
            run_id=d.get("run_id", ""),
            created_utc=d.get("created_utc", ""),
            updated_utc=d.get("updated_utc", ""),
        )
        for cd in d.get("comments", []):
            edits.comments.append(Comment.from_dict(cd))
        return edits

    def to_agent_format(self) -> str:
        """Export comments as structured format for agent copy-paste.

        Returns a compact JSON block that agents can parse directly.
        """
        export = {
            "review_feedback": {
                "run_id": self.run_id,
                "exported_utc": datetime.now(timezone.utc).isoformat(),
                "total_comments": len(self.comments),
                "open_comments": len([c for c in self.comments if c.status == "open"]),
                "items": [],
            }
        }
        for c in self.comments:
            if c.status == "open":
                export["review_feedback"]["items"].append({
                    "address": c.address.to_string(),
                    "comment": c.text,
                    "address_data": c.address.to_dict(),
                })
        return json.dumps(export, indent=2, ensure_ascii=False)


def edits_path(run_dir: Path) -> Path:
    """Return the path to review_edits.json in the run directory."""
    return Path(run_dir) / "review_edits.json"


def load_edits(run_dir: Path) -> ReviewEdits:
    """Load review edits from run directory, creating empty if missing."""
    path = edits_path(run_dir)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return ReviewEdits.from_dict(data)
        except (json.JSONDecodeError, KeyError):
            pass
    # Create new empty edits
    edits = ReviewEdits(
        run_id=Path(run_dir).name,
        created_utc=datetime.now(timezone.utc).isoformat(),
        updated_utc=datetime.now(timezone.utc).isoformat(),
    )
    return edits


def save_edits(run_dir: Path, edits: ReviewEdits) -> Path:
    """Save review edits to run directory. Returns path to saved file."""
    path = edits_path(run_dir)
    edits.updated_utc = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(edits.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path
