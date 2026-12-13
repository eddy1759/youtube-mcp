"""Owner-operated Google identity bootstrap; never persist the bootstrap tokens."""
import json
import secrets

from google.auth.transport.requests import Request
from google.oauth2 import id_token
from google_auth_oauthlib.flow import InstalledAppFlow


def identify_owner(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    if not config.get("installed", {}).get("client_id"):
        raise ValueError("Use a Google Desktop OAuth client JSON")
    nonce = secrets.token_urlsafe(32)
    flow = InstalledAppFlow.from_client_config(
        config, scopes=["openid", "https://www.googleapis.com/auth/userinfo.email"],
        autogenerate_code_verifier=True,
    )
    credentials = flow.run_local_server(host="127.0.0.1", port=0, nonce=nonce,
                                        prompt="select_account", access_type="online")
    claims = id_token.verify_oauth2_token(credentials.id_token, Request(),
                                         config["installed"]["client_id"])
    if claims.get("nonce") != nonce or claims.get("email_verified") is not True:
        raise ValueError("Google identity verification failed")
    subject = claims.get("sub", "")
    if not subject.isascii() or not subject.isdecimal():
        raise ValueError("Invalid Google subject")
    return {"owner_subject": subject, "verified_email": claims.get("email"),
            "note": "Set YT_MCP_REMOTE_OWNER_SUB to owner_subject; no bootstrap credentials saved."}
