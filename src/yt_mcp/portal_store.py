"""Hashed opaque browser sessions, one-time login transactions, local client denylist."""
import hashlib
import secrets
import time


def hashed(value):
    return hashlib.sha256(value.encode()).hexdigest()


class PortalStore:
    def __init__(self, store):
        self.store = store

    def allow_client(self, client):
        if not 1 <= len(client) <= 2048:
            return False
        now = time.time()
        with self.store.transaction() as conn:
            row = conn.execute("SELECT blocked FROM remote_clients WHERE client_id=?", (client,)).fetchone()
            if row and row["blocked"]:
                return False
            conn.execute("INSERT INTO remote_clients VALUES (?,?,?,0) ON CONFLICT(client_id)"
                         " DO UPDATE SET last_seen=excluded.last_seen", (client, now, now))
        return True

    def clients(self):
        with self.store.connection() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM remote_clients ORDER BY last_seen DESC LIMIT 100")]

    def block(self, client):
        with self.store.transaction() as conn:
            result = conn.execute("UPDATE remote_clients SET blocked=1 WHERE client_id=?", (client,))
            if not result.rowcount:
                raise ValueError("Unknown client")
            self.audit(conn, "block_client", client)

    @staticmethod
    def audit(conn, event, target):
        conn.execute("INSERT INTO portal_audit(event,target,occurred_at) VALUES (?,?,?)",
                     (event, target, time.time()))

    def begin(self):
        state, browser, verifier, nonce = (secrets.token_urlsafe(48) for _ in range(4))
        with self.store.transaction() as conn:
            conn.execute("DELETE FROM portal_login WHERE expires_at<=?", (time.time(),))
            conn.execute("INSERT INTO portal_login VALUES (?,?,?,?,?)",
                         (hashed(state), hashed(browser), verifier, nonce, time.time()+300))
        return state, browser, verifier, nonce

    def consume(self, state, browser):
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM portal_login WHERE state_hash=? AND browser_hash=?"
                               " AND expires_at>?", (hashed(state), hashed(browser), time.time())).fetchone()
            if not row:
                raise ValueError("Invalid or expired login")
            conn.execute("DELETE FROM portal_login WHERE state_hash=?", (hashed(state),))
            return dict(row)

    def session(self, subject):
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.store.transaction() as conn:
            conn.execute("DELETE FROM portal_sessions WHERE expires_at<=?", (time.time(),))
            conn.execute("INSERT INTO portal_sessions VALUES (?,?,?,?)",
                         (hashed(token), csrf, subject, time.time()+1800))
        return token

    def get(self, token, subject):
        if not token:
            return None
        with self.store.connection() as conn:
            row = conn.execute("SELECT * FROM portal_sessions WHERE token_hash=? AND subject=?"
                               " AND expires_at>?", (hashed(token), subject, time.time())).fetchone()
        return dict(row) if row else None

    def logout(self, token):
        with self.store.transaction() as conn:
            conn.execute("DELETE FROM portal_sessions WHERE token_hash=?", (hashed(token),))
