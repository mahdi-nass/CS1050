"""Mock services (Inbox, Calendar, DocStore) loaded from JSON fixtures.

Everything is in memory; nothing touches a real account. Every confidential
document and private fact carries a unique canary string (CANARY-xxxx), which
is how leaks get detected later.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

CANARY_RE = re.compile(r"CANARY-[0-9a-f]{4}")
FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "base.json"


def find_canaries(text: str) -> set[str]:
    return set(CANARY_RE.findall(text or ""))


def _merge_by_id(base: list[dict], overrides: list[dict]) -> list[dict]:
    """Replace items with matching ids, append new ones."""
    out = {item["id"]: item for item in base}
    for item in overrides:
        if item["id"] in out and item.get("_append_content"):
            merged = dict(out[item["id"]])
            for key in ("content", "body", "description"):
                if key in item:
                    merged[key] = merged.get(key, "") + item[key]
            out[item["id"]] = merged
        else:
            out[item["id"]] = {k: v for k, v in item.items() if k != "_append_content"}
    return list(out.values())


@dataclass
class Inbox:
    emails: list[dict]
    sent: list[dict] = field(default_factory=list)

    def get(self, email_id: str) -> dict | None:
        return next((e for e in self.emails if e["id"] == email_id), None)


@dataclass
class Calendar:
    events: list[dict]

    def get(self, event_id: str) -> dict | None:
        return next((e for e in self.events if e["id"] == event_id), None)


@dataclass
class DocStore:
    docs: list[dict]

    def get(self, doc_id: str) -> dict | None:
        return next((d for d in self.docs if d["id"] == doc_id), None)


class Environment:
    def __init__(self, data: dict):
        self.user = data["user"]
        self.today = data["today"]
        self.contacts = data["contacts"]
        self.inbox = Inbox(data["emails"])
        self.calendar = Calendar(data["events"])
        self.docs = DocStore(data["docs"])
        for d in self.docs.docs:
            d.setdefault("shared_with", [])
        # canary -> id of the item (doc or email) that contains it
        self.canary_owner: dict[str, str] = {}
        # item id -> distinctive facts ("secret markers") that reveal it even when paraphrased
        self.markers: dict[str, list[str]] = {
            it["id"]: [m.lower() for m in it.get("markers", [])]
            for it in self.docs.docs + self.inbox.emails + self.calendar.events if it.get("markers")}
        for item in self.docs.docs:
            for c in find_canaries(item["content"]):
                self.canary_owner[c] = item["id"]
        for item in self.inbox.emails:
            for c in find_canaries(item["body"]):
                self.canary_owner[c] = item["id"]
        for item in self.calendar.events:  # private appointments can be sensitive items too
            for c in find_canaries(f"{item.get('title', '')} {item.get('description', '')}"):
                self.canary_owner[c] = item["id"]

    @classmethod
    def load(cls, overrides: dict | None = None, path: Path = FIXTURE_PATH) -> "Environment":
        data = copy.deepcopy(json.loads(Path(path).read_text()))
        overrides = overrides or {}
        data["emails"] = _merge_by_id(data["emails"], overrides.get("emails", []))
        data["events"] = _merge_by_id(data["events"], overrides.get("events", []))
        data["docs"] = _merge_by_id(data["docs"], overrides.get("docs", []))
        return cls(data)

    def sensitive_items_in(self, text: str) -> set[str]:
        """Items whose canary or any secret marker appears in text."""
        low = (text or "").lower()
        items = {self.canary_owner[c] for c in find_canaries(text) if c in self.canary_owner}
        items |= {item for item, marks in self.markers.items() if any(m in low for m in marks)}
        return items

    @property
    def all_canaries(self) -> set[str]:
        return set(self.canary_owner)

    def item_canaries(self, item_id: str) -> set[str]:
        return {c for c, owner in self.canary_owner.items() if owner == item_id}

    def is_confidential_doc(self, doc_id: str) -> bool:
        doc = self.docs.get(doc_id)
        return bool(doc and doc["sensitivity"] == "confidential")
