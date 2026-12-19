"""Dropbox push: each new issue lands in a Dropbox folder the e-reader syncs.

The point is a Kobo. Its stock firmware has no OPDS, but it syncs the
`/Apps/Rakuten Kobo` folder of a linked Dropbox on every sync, so an issue
written there shows up in the library without a tap. Anything else that
watches a Dropbox folder (Calibre, a script) gets the same thing.

Unlike email and the webhook, this does carry the content. It goes only to
storage the reader chose and linked themselves, and only the EPUB.

Shape of the integration:

- **One Dropbox app per instance** (`DROPBOX_APP_KEY` / `DROPBOX_APP_SECRET`),
  "Full Dropbox" access, because the Kobo folder belongs to Kobo's own app and
  an app-folder app could only write into `/Apps/<its own name>`. Scopes:
  `files.content.write` and `account_info.read`.
- **Offline refresh token per catalogue**, Fernet-encrypted at rest like the
  webhook secret. A short-lived access token is minted for each push and never
  stored.
- **Fixed redirect URI** (`{BASE_URL}/dropbox/callback`), since Dropbox wants an
  exact match and the secret must not travel through Dropbox's logs. The
  `state` is the catalogue secret plus a nonce, Fernet-sealed with a ten-minute
  lifetime; the nonce must also match a cookie set when the flow began, so a
  callback link sent by someone else cannot bind their flow to your browser.
"""

import json
import logging
import re
import secrets as pysecrets

import httpx

from . import config

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://www.dropbox.com/oauth2/authorize"
TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
REVOKE_URL = "https://api.dropboxapi.com/2/auth/token/revoke"
ACCOUNT_URL = "https://api.dropboxapi.com/2/users/get_current_account"
UPLOAD_URL = "https://content.dropboxapi.com/2/files/upload"

SCOPES = "files.content.write account_info.read"
DEFAULT_FOLDER = "/Apps/Rakuten Kobo"
STATE_TTL = 600
NONCE_COOKIE = "matins_dropbox"
CALLBACK_PATH = "/dropbox/callback"
TIMEOUT = 20


class DropboxError(Exception):
    """A Dropbox call failed; the message is safe to show the reader."""


def enabled() -> bool:
    return config.get_dropbox_app() is not None


def redirect_uri(base_url: str) -> str:
    return f"{base_url.rstrip('/')}{CALLBACK_PATH}"


def new_nonce() -> str:
    return pysecrets.token_urlsafe(16)


def authorize_url(base_url: str, state: str) -> str:
    app = config.get_dropbox_app()
    if app is None:
        raise DropboxError("Dropbox is not configured on this server.")
    params = {
        "client_id": app[0],
        "response_type": "code",
        "redirect_uri": redirect_uri(base_url),
        "token_access_type": "offline",
        "scope": SCOPES,
        "state": state,
    }
    return str(httpx.URL(AUTHORIZE_URL, params=params))


def normalize_folder(raw: str | None) -> str:
    """A Dropbox folder path: leading slash, no trailing one, no `..`."""
    folder = (raw or "").strip().replace("\\", "/")
    if not folder:
        return DEFAULT_FOLDER
    parts = [p for p in folder.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise ValueError("The Dropbox folder cannot contain . or .. segments.")
    return "/" + "/".join(parts) if parts else ""


def file_name(title: str) -> str:
    """`Matins — Saturday 19 December 2026` → `Matins - Saturday 19 December 2026.epub`.

    The issue title is unique per day, so a recompose overwrites the morning's
    file instead of piling up `(1)` copies in the library."""
    name = title.replace("—", "-").replace("–", "-")
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name)
    name = re.sub(r"\s+", " ", name).strip(" .") or "Matins"
    return f"{name}.epub"


async def exchange_code(code: str, base_url: str) -> str:
    """Trade the authorization code for an offline refresh token."""
    data = await _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri(base_url),
        }
    )
    token = data.get("refresh_token")
    if not token:
        raise DropboxError("Dropbox did not return a refresh token.")
    return str(token)


async def access_token(refresh_token: str) -> str:
    data = await _token_request(
        {"grant_type": "refresh_token", "refresh_token": refresh_token}
    )
    token = data.get("access_token")
    if not token:
        raise DropboxError("Dropbox did not return an access token.")
    return str(token)


async def account_name(token: str) -> str | None:
    """The linked account's display name, for the settings page. Best effort."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                ACCOUNT_URL, headers=_bearer(token), timeout=TIMEOUT
            )
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    name = (body.get("name") or {}).get("display_name") or body.get("email")
    return str(name) if name else None


async def upload(token: str, folder: str, name: str, content: bytes) -> str:
    """Write the file, replacing one of the same name. Returns its path."""
    path = f"{folder.rstrip('/')}/{name}"
    arg = {"path": path, "mode": "overwrite", "autorename": False, "mute": True}
    headers = {
        **_bearer(token),
        "Content-Type": "application/octet-stream",
        # Dropbox-API-Arg is an HTTP header, so non-ASCII must be escaped.
        "Dropbox-API-Arg": json.dumps(arg, ensure_ascii=True),
    }
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                UPLOAD_URL, content=content, headers=headers, timeout=60
            )
    except httpx.HTTPError as e:
        raise DropboxError(f"Dropbox could not be reached: {e}") from e
    if response.status_code != 200:
        raise DropboxError(_describe(response))
    return path


async def revoke(refresh_token: str) -> None:
    """Best effort: a disconnect must succeed locally even if Dropbox is down."""
    try:
        token = await access_token(refresh_token)
        async with httpx.AsyncClient() as client:
            await client.post(REVOKE_URL, headers=_bearer(token), timeout=TIMEOUT)
    except (DropboxError, httpx.HTTPError) as e:
        logger.info("dropbox revoke failed: %s", e)


async def push(refresh_token: str, folder: str, title: str, content: bytes) -> str:
    token = await access_token(refresh_token)
    return await upload(token, folder, file_name(title), content)


async def _token_request(form: dict[str, str]) -> dict:
    app = config.get_dropbox_app()
    if app is None:
        raise DropboxError("Dropbox is not configured on this server.")
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                TOKEN_URL, data=form, auth=app, timeout=TIMEOUT
            )
    except httpx.HTTPError as e:
        raise DropboxError(f"Dropbox could not be reached: {e}") from e
    if response.status_code != 200:
        raise DropboxError(_describe(response))
    try:
        return response.json()
    except ValueError as e:
        raise DropboxError("Dropbox answered with something that is not JSON.") from e


def _describe(response: httpx.Response) -> str:
    """Dropbox's own error summary, which names the problem (`invalid_grant`,
    `path/insufficient_space`, `missing_scope`), without echoing tokens."""
    try:
        body = response.json()
    except ValueError:
        body = {}
    summary = body.get("error_summary") or body.get("error_description") or body.get("error")
    if isinstance(summary, dict):
        summary = summary.get(".tag")
    detail = f": {summary}" if summary else ""
    return f"Dropbox refused ({response.status_code}){detail}"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
