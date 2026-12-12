"""Versioned channel-specific metadata templates; no dynamic code or network access."""
import json
import re

from yt_mcp.metadata import preview_metadata

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}", re.ASCII)


class Templates:
    def __init__(self, store):
        self.store = store

    def save(self, channel_id: str, name: str, footer: str, tags: list[str]) -> dict:
        if not NAME.fullmatch(name) or not preview_metadata("Template", footer, tags)["valid"]:
            raise ValueError("Invalid template")
        with self.store.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM metadata_templates WHERE channel_id=? AND name=?"
                " ORDER BY version DESC LIMIT 1", (channel_id, name),
            ).fetchone()
            if existing and existing["footer"] == footer and json.loads(existing["tags_json"]) == tags:
                return self._view(existing)
            version = existing["version"] + 1 if existing else 1
            conn.execute("INSERT INTO metadata_templates VALUES (?,?,?,?,?)",
                         (channel_id, name, version, footer, json.dumps(tags)))
        return self.get(channel_id, name, version)

    @staticmethod
    def _view(row):
        return {"name": row["name"], "version": row["version"],
                "footer": row["footer"], "tags": json.loads(row["tags_json"])}

    def get(self, channel_id: str, name: str, version: int) -> dict:
        with self.store.connection() as conn:
            row = conn.execute(
                "SELECT * FROM metadata_templates WHERE channel_id=? AND name=? AND version=?",
                (channel_id, name, version),
            ).fetchone()
            if not row:
                raise ValueError("TEMPLATE_NOT_FOUND")
            return self._view(row)

    def list(self, channel_id: str, limit: int = 50, offset: int = 0) -> list[dict]:
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid pagination")
        with self.store.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM metadata_templates WHERE channel_id=?"
                " ORDER BY name,version DESC LIMIT ? OFFSET ?", (channel_id, limit, offset),
            )
            return [self._view(row) for row in rows]

    def apply(self, channel_id, name, version, title, description, tags):
        template = self.get(channel_id, name, version)
        footer = template["footer"]
        merged = description if not footer else description.rstrip() + "\n\n" + footer
        combined = list(dict.fromkeys([*tags, *template["tags"]]))
        return {"title": title, "description": merged, "tags": combined,
                "template": {"name": name, "version": version},
                "validation": preview_metadata(title, merged, combined)}
