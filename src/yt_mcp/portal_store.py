"""Owner portal state, per-client grants and revocable OAuth grant inventory."""
import hashlib
import json
import secrets
import time

from yt_mcp.remote_permissions import DEFAULT, GROUPS, allowed_tools


def hashed(value):
    return hashlib.sha256(value.encode()).hexdigest()


class PortalStore:
    def __init__(self, store):
        self.store = store

    def observe_client(self, client, client_name=None):
        if not isinstance(client, str) or not 1 <= len(client) <= 2048:
            raise ValueError("Invalid OAuth client identifier")
        if client_name is not None and not isinstance(client_name, str):
            client_name = None
        now = time.time()
        with self.store.transaction() as conn:
            existed = conn.execute(
                "SELECT 1 FROM remote_clients WHERE client_id=?", (client,)
            ).fetchone()
            conn.execute(
                "INSERT INTO remote_clients(client_id,first_seen,last_seen,blocked,client_name,registered_at) "
                "VALUES (?,?,?,0,?,?) ON CONFLICT(client_id) DO UPDATE SET "
                "client_name=COALESCE(excluded.client_name,remote_clients.client_name), "
                "registered_at=COALESCE(remote_clients.registered_at,excluded.registered_at), "
                "last_seen=excluded.last_seen",
                (client, now, now, (client_name or "")[:200] or None, now),
            )
            if not existed:
                self.audit(conn, "client_registered", client)

    def is_blocked(self, client):
        with self.store.connection() as conn:
            row = conn.execute(
                "SELECT blocked,revoked_at FROM remote_clients WHERE client_id=?", (client,)
            ).fetchone()
        return bool(row and (row["blocked"] or row["revoked_at"] is not None))

    def allow_client(self, client, tool=None, ceiling=None):
        if not isinstance(client, str) or not 1 <= len(client) <= 2048:
            return False
        now = time.time()
        with self.store.connection() as conn:
            row = conn.execute(
                "SELECT blocked,revoked_at,capabilities_json,last_seen FROM remote_clients WHERE client_id=?",
                (client,),
            ).fetchone()
        if row and (row["blocked"] or row["revoked_at"] is not None):
            return False
        # Listing tools checks every tool, so do not write to disk each time.
        if row is None or now - row["last_seen"] >= 60:
            with self.store.transaction() as conn:
                conn.execute(
                    "INSERT INTO remote_clients(client_id,first_seen,last_seen,blocked) "
                    "VALUES (?,?,?,0) ON CONFLICT(client_id) DO UPDATE SET last_seen=excluded.last_seen",
                    (client, now, now),
                )
        if tool is None:
            return True
        try:
            granted = (frozenset(json.loads(row["capabilities_json"]))
                       if row and row["capabilities_json"] is not None else DEFAULT)
        except (TypeError, ValueError):
            return False
        if granted - GROUPS.keys():
            return False
        return tool in allowed_tools(granted & ceiling)

    def record_grant(self, client, grant_id, client_name=None):
        if not isinstance(client, str) or not 1 <= len(client) <= 2048:
            return False
        if not isinstance(grant_id, str) or not 1 <= len(grant_id) <= 256:
            return False
        if client_name is not None and not isinstance(client_name, str):
            client_name = None
        now = time.time()
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT blocked,revoked_at FROM remote_clients WHERE client_id=?", (client,)
            ).fetchone()
            if row and (row["blocked"] or row["revoked_at"] is not None):
                return False
            conn.execute(
                "INSERT INTO remote_clients(client_id,first_seen,last_seen,blocked,client_name,last_auth_at) "
                "VALUES (?,?,?,0,?,?) ON CONFLICT(client_id) DO UPDATE SET "
                "last_seen=excluded.last_seen,last_auth_at=excluded.last_auth_at,"
                "client_name=COALESCE(excluded.client_name,remote_clients.client_name)",
                (client, now, now, (client_name or "")[:200] or None, now),
            )
            inserted = conn.execute(
                "INSERT OR IGNORE INTO remote_client_grants(client_id,grant_id,created_at) VALUES (?,?,?)",
                (client, grant_id, now),
            )
            if inserted.rowcount:
                self.audit(conn, "client_authorized", client)
            return True

    def set_grants(self, client, selected, ceiling):
        if selected - GROUPS.keys() or selected - ceiling:
            raise ValueError("Invalid or unavailable client capability")
        with self.store.transaction() as conn:
            result = conn.execute(
                "UPDATE remote_clients SET capabilities_json=? WHERE client_id=? "
                "AND blocked=0 AND revoked_at IS NULL",
                (json.dumps(sorted(selected)), client),
            )
            if not result.rowcount:
                raise ValueError("Unknown, blocked or revoked client")
            self.audit(conn, "set_client_grants", client + "|" + ",".join(sorted(selected)))

    def clients(self):
        with self.store.connection() as conn:
            rows = conn.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM remote_client_grants g "
                "WHERE g.client_id=c.client_id AND g.revoked_at IS NULL) AS active_grants "
                "FROM remote_clients c ORDER BY c.last_seen DESC LIMIT 200"
            ).fetchall()
        return [dict(row) for row in rows]

    def client_grants(self, client):
        with self.store.connection() as conn:
            rows = conn.execute(
                "SELECT grant_id,created_at,revoked_at FROM remote_client_grants "
                "WHERE client_id=? ORDER BY created_at", (client,)
            ).fetchall()
        return [dict(row) for row in rows]

    def block(self, client):
        with self.store.transaction() as conn:
            result = conn.execute(
                "UPDATE remote_clients SET blocked=1 WHERE client_id=? AND revoked_at IS NULL",
                (client,),
            )
            if not result.rowcount:
                raise ValueError("Unknown or permanently revoked client")
            self.audit(conn, "block_client", client)

    def unblock(self, client):
        with self.store.transaction() as conn:
            result = conn.execute(
                "UPDATE remote_clients SET blocked=0 WHERE client_id=? AND revoked_at IS NULL",
                (client,),
            )
            if not result.rowcount:
                raise ValueError("Unknown or permanently revoked client")
            self.audit(conn, "unblock_client", client)

    def revoke_client(self, client):
        now = time.time()
        with self.store.transaction() as conn:
            result = conn.execute(
                "UPDATE remote_clients SET blocked=1,revoked_at=COALESCE(revoked_at,?) "
                "WHERE client_id=?", (now, client)
            )
            if not result.rowcount:
                raise ValueError("Unknown client")
            grants = conn.execute(
                "SELECT grant_id FROM remote_client_grants WHERE client_id=? AND revoked_at IS NULL",
                (client,),
            ).fetchall()
            self.audit(conn, "revoke_client", client)
            return [row["grant_id"] for row in grants]

    def mark_grant_revoked(self, client, grant_id):
        with self.store.transaction() as conn:
            conn.execute(
                "UPDATE remote_client_grants SET revoked_at=COALESCE(revoked_at,?) "
                "WHERE client_id=? AND grant_id=?", (time.time(), client, grant_id)
            )

    @staticmethod
    def audit(conn, event, target):
        now = time.time()
        conn.execute(
            "INSERT INTO portal_audit(event,target,occurred_at) VALUES (?,?,?)",
            (event, target, now),
        )
        conn.execute("DELETE FROM portal_audit WHERE occurred_at<?", (now - 180 * 86400,))

    def audit_event(self, event, target):
        with self.store.transaction() as conn:
            self.audit(conn, event, target)

    def audit_events(self, limit=30):
        if not 1 <= limit <= 100:
            raise ValueError("Invalid audit limit")
        with self.store.connection() as conn:
            rows = conn.execute(
                "SELECT event,target,occurred_at FROM portal_audit "
                "ORDER BY occurred_at DESC,id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def begin(self, purpose="owner", metadata=None):
        if purpose not in ("owner", "channel"):
            raise ValueError("Invalid login purpose")
        state, browser, verifier, nonce = (secrets.token_urlsafe(48) for _ in range(4))
        with self.store.transaction() as conn:
            conn.execute("DELETE FROM portal_login WHERE expires_at<=?", (time.time(),))
            conn.execute(
                "INSERT INTO portal_login(state_hash,browser_hash,verifier,nonce,expires_at,purpose,metadata_json) "
                "VALUES (?,?,?,?,?,?,?)",
                (hashed(state), hashed(browser), verifier, nonce, time.time()+300,
                 purpose, json.dumps(metadata or {}, separators=(",", ":"))),
            )
        return state, browser, verifier, nonce

    def consume(self, state, browser, purpose="owner"):
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM portal_login WHERE state_hash=? AND browser_hash=? "
                "AND purpose=? AND expires_at>?",
                (hashed(state), hashed(browser), purpose, time.time()),
            ).fetchone()
            if not row:
                raise ValueError("Invalid or expired login")
            conn.execute("DELETE FROM portal_login WHERE state_hash=?", (hashed(state),))
            result = dict(row)
            result["metadata"] = json.loads(result.pop("metadata_json") or "{}")
            return result

    def session(self, subject):
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = time.time()
        with self.store.transaction() as conn:
            conn.execute("DELETE FROM portal_sessions WHERE expires_at<=?", (now,))
            old = conn.execute(
                "SELECT token_hash FROM portal_sessions WHERE subject=? ORDER BY created_at DESC",
                (subject,),
            ).fetchall()
            for row in old[9:]:
                conn.execute("DELETE FROM portal_sessions WHERE token_hash=?", (row["token_hash"],))
            conn.execute(
                "INSERT INTO portal_sessions(token_hash,csrf,subject,expires_at,created_at,last_seen) "
                "VALUES (?,?,?,?,?,?)",
                (hashed(token), csrf, subject, now+1800, now, now),
            )
            self.audit(conn, "owner_session_created", subject)
        return token

    def get(self, token, subject):
        if not token:
            return None
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM portal_sessions WHERE token_hash=? AND subject=? AND expires_at>?",
                (hashed(token), subject, time.time()),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE portal_sessions SET last_seen=? WHERE token_hash=?",
                    (time.time(), hashed(token)),
                )
                return dict(row)
        return None

    def is_session(self, token, subject):
        """Read-only check, cheap enough to run while under load."""
        if not token:
            return False
        with self.store.connection() as conn:
            return conn.execute(
                "SELECT 1 FROM portal_sessions WHERE token_hash=? AND subject=? AND expires_at>?",
                (hashed(token), subject, time.time())).fetchone() is not None

    def active_sessions(self, subject):
        with self.store.connection() as conn:
            rows = conn.execute(
                "SELECT created_at,last_seen,expires_at FROM portal_sessions "
                "WHERE subject=? AND expires_at>? ORDER BY last_seen DESC",
                (subject, time.time()),
            ).fetchall()
        return [dict(row) for row in rows]

    def revoke_sessions(self, subject):
        with self.store.transaction() as conn:
            result = conn.execute("DELETE FROM portal_sessions WHERE subject=?", (subject,))
            self.audit(conn, "revoke_owner_sessions", subject)
            return result.rowcount

    def logout(self, token):
        if not token:
            return
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT subject FROM portal_sessions WHERE token_hash=?", (hashed(token),)
            ).fetchone()
            conn.execute("DELETE FROM portal_sessions WHERE token_hash=?", (hashed(token),))
            if row:
                self.audit(conn, "owner_session_revoked", row["subject"])
