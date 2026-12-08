"""Gmail drafts through the official API. Scope: gmail.compose only, used to create drafts.

This module never sends mail: it only calls users.drafts.create. The Google packages are optional
(pip install -e ".[gmail]") and are imported only inside functions, so the rest of the tool works without them.
"""
from __future__ import annotations

import base64
import mimetypes
import os
from email.message import EmailMessage
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .drafting import Draft

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]
INSTALL_HINT = 'Gmail support needs two extra packages. Run: pip install -e ".[gmail]"'


class GmailError(Exception):
    """Gmail is not set up or a call failed. The message says what to do."""


def _google_libs():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as e:
        raise GmailError(INSTALL_HINT) from e
    return Request, Credentials, InstalledAppFlow, build


def _save_token(token_file: Path, creds) -> None:
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    try:
        os.chmod(token_file, 0o600)
    except OSError:  # not supported on every platform
        pass


def _load_credentials(cfg: dict, interactive: bool):
    Request, Credentials, InstalledAppFlow, _ = _google_libs()
    cred_file = Path(cfg["gmail"]["credentials_file"])
    token_file = Path(cfg["gmail"]["token_file"])
    creds = None
    if token_file.is_file():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
    if creds is not None and creds.valid:
        return creds
    if creds is not None and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_token(token_file, creds)
            return creds
        except Exception:  # refresh token revoked or expired: sign in again below
            creds = None
    if not interactive:
        raise GmailError("Gmail is not authorized yet. Run: oppilot gmail-auth")
    if not cred_file.is_file():
        raise GmailError(f"Gmail credentials file not found: {cred_file}. Follow docs/GMAIL.md")
    flow = InstalledAppFlow.from_client_secrets_file(str(cred_file), SCOPES)
    creds = flow.run_local_server(port=0)
    _save_token(token_file, creds)
    return creds


def authorize(cfg: dict) -> None:
    """Sign in once in the browser and save the token. Does nothing if the saved token still works."""
    _load_credentials(cfg, interactive=True)


def build_message(draft: "Draft") -> EmailMessage:
    """Plain text body plus the attachments (the CV as a PDF). No From header: Gmail fills it in."""
    msg = EmailMessage()
    if draft.to:
        msg["To"] = draft.to
    msg["Subject"] = draft.subject
    msg.set_content(draft.body)
    for name in draft.attachments:
        path = Path(name)
        if not path.is_file():
            continue
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    return msg


def raw_message(draft: "Draft") -> str:
    return base64.urlsafe_b64encode(build_message(draft).as_bytes()).decode("ascii")


def create_draft(cfg: dict, draft: "Draft") -> str:
    """Create a Gmail draft and return its id. Never sends."""
    *_, build = _google_libs()
    creds = _load_credentials(cfg, interactive=False)
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    result = service.users().drafts().create(userId="me", body={"message": {"raw": raw_message(draft)}}).execute()
    return str(result["id"])
