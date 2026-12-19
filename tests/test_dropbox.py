import re
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet
from test_matins import _csrf, _signup_without_readwise, client  # noqa: F401

from later_ink.matins import dropbox
from later_ink.matins.db import MatinsStore


def test_file_name_is_filesystem_safe_and_stable_per_day():
    assert dropbox.file_name("Matins — Saturday 19 December 2026") == (
        "Matins - Saturday 19 December 2026.epub"
    )
    assert dropbox.file_name('a/b:c*?"<>|') == "abc.epub"
    assert dropbox.file_name("   ") == "Matins.epub"


def test_normalize_folder():
    assert dropbox.normalize_folder("") == "/Apps/Rakuten Kobo"
    assert dropbox.normalize_folder("Apps/Rakuten Kobo/") == "/Apps/Rakuten Kobo"
    assert dropbox.normalize_folder("/") == ""
    with pytest.raises(ValueError):
        dropbox.normalize_folder("/Apps/../secret")


def test_store_encrypts_the_refresh_token_and_follows_the_catalogue(tmp_path):
    store = MatinsStore(str(tmp_path / "app.db"), Fernet(Fernet.generate_key()))
    store.set_dropbox("old", refresh_token="rt-value", folder="/Apps/Rakuten Kobo", account="Ivo")
    raw = store._conn().execute("SELECT refresh_token FROM dropbox").fetchone()[0]
    assert "rt-value" not in raw
    assert store.get_dropbox("old").refresh_token == "rt-value"

    store.rename_secret("old", "new")
    assert store.get_dropbox("old") is None
    assert store.get_dropbox("new").account == "Ivo"

    store.delete_user_data("new")
    assert store.get_dropbox("new") is None


def test_seal_expires_and_rejects_tampering(tmp_path):
    store = MatinsStore(str(tmp_path / "app.db"), Fernet(Fernet.generate_key()))
    sealed = store.seal("secret nonce")
    assert store.unseal(sealed, ttl=600) == "secret nonce"
    assert store.unseal(sealed[:-2] + "xx", ttl=600) is None
    assert store.unseal("not-a-token", ttl=600) is None


@pytest.fixture()
def linked(client, monkeypatch):  # noqa: F811
    """A catalogue with Dropbox linked through the real connect/callback flow."""
    monkeypatch.setenv("DROPBOX_APP_KEY", "app-key")
    monkeypatch.setenv("DROPBOX_APP_SECRET", "app-secret")
    uploads: list[dict] = []

    async def fake_exchange(code, base_url):
        assert code == "the-code"
        assert base_url == "https://matins.example"
        return "refresh-1"

    async def fake_access(refresh):
        assert refresh == "refresh-1"
        return "access-1"

    async def fake_account(token):
        return "Ivo B"

    async def fake_upload(token, folder, name, content):
        uploads.append({"token": token, "folder": folder, "name": name, "content": content})
        return f"{folder}/{name}"

    monkeypatch.setattr(dropbox, "exchange_code", fake_exchange)
    monkeypatch.setattr(dropbox, "access_token", fake_access)
    monkeypatch.setattr(dropbox, "account_name", fake_account)
    monkeypatch.setattr(dropbox, "upload", fake_upload)

    # The nonce cookie is Secure (BASE_URL is https), so talk https to keep it.
    client.base_url = "https://testserver"
    secret = _signup_without_readwise(client)
    csrf = _csrf(client, secret)
    start = client.get(
        f"/{secret}/settings/dropbox/connect?csrf={csrf}", follow_redirects=False
    )
    assert start.status_code == 303
    target = urlsplit(start.headers["location"])
    assert target.netloc == "www.dropbox.com"
    query = parse_qs(target.query)
    assert query["redirect_uri"] == ["https://matins.example/dropbox/callback"]
    assert query["token_access_type"] == ["offline"]
    # The secret never travels to Dropbox in the clear.
    assert secret not in start.headers["location"]

    back = client.get(
        "/dropbox/callback",
        params={"state": query["state"][0], "code": "the-code"},
        follow_redirects=False,
    )
    assert back.status_code == 303, back.text
    assert back.headers["location"].startswith(f"/{secret}/settings")
    return client, secret, csrf, uploads


def test_connect_links_dropbox_and_settings_show_it(linked):
    client, secret, _csrf_token, _uploads = linked
    page = client.get(f"/{secret}/settings")
    assert "Linked as Ivo B" in page.text
    assert 'value="/Apps/Rakuten Kobo"' in page.text


def test_connect_needs_a_valid_csrf_and_a_configured_app(client, monkeypatch):  # noqa: F811
    secret = _signup_without_readwise(client)
    csrf = _csrf(client, secret)
    assert "Connect Dropbox" not in client.get(f"/{secret}/settings").text
    off = client.get(f"/{secret}/settings/dropbox/connect?csrf={csrf}", follow_redirects=False)
    assert off.status_code == 404

    monkeypatch.setenv("DROPBOX_APP_KEY", "k")
    monkeypatch.setenv("DROPBOX_APP_SECRET", "s")
    assert "Connect Dropbox" in client.get(f"/{secret}/settings").text
    bad = client.get(f"/{secret}/settings/dropbox/connect?csrf=nope", follow_redirects=False)
    assert bad.status_code == 403


def test_callback_without_the_starting_cookie_is_refused(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DROPBOX_APP_KEY", "k")
    monkeypatch.setenv("DROPBOX_APP_SECRET", "s")
    secret = _signup_without_readwise(client)
    csrf = _csrf(client, secret)
    start = client.get(f"/{secret}/settings/dropbox/connect?csrf={csrf}", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    client.cookies.clear()
    resp = client.get("/dropbox/callback", params={"state": state, "code": "c"})
    assert resp.status_code == 400
    assert client.app.state.matins.get_dropbox(secret) is None


def test_a_composed_issue_is_pushed_and_can_be_resent(linked):
    client, secret, csrf, uploads = linked
    client.post(f"/{secret}/save", json={"url": "https://example.com/later"})
    built = client.post(f"/{secret}/issues/build", data={"csrf": csrf}, follow_redirects=False)
    assert built.status_code == 303

    [upload] = uploads
    assert upload["token"] == "access-1"
    assert upload["folder"] == "/Apps/Rakuten Kobo"
    assert re.fullmatch(r"Matins - \w+ \d{2} \w+ \d{4}\.epub", upload["name"])
    assert upload["content"][:2] == b"PK"
    assert client.app.state.matins.get_dropbox(secret).last_path.endswith(upload["name"])

    client.post(f"/{secret}/settings/dropbox", data={"csrf": csrf, "folder": "Books/Matins/"})
    resent = client.post(
        f"/{secret}/settings/dropbox/push", data={"csrf": csrf}, follow_redirects=False
    )
    assert "Copied" in resent.headers["location"]
    assert uploads[-1]["folder"] == "/Books/Matins"


def test_a_failed_push_is_shown_and_does_not_break_delivery(linked, monkeypatch):
    client, secret, csrf, _uploads = linked

    async def refused(token, folder, name, content):
        raise dropbox.DropboxError("Dropbox refused (409): path/insufficient_space/")

    monkeypatch.setattr(dropbox, "upload", refused)
    client.post(f"/{secret}/save", json={"url": "https://example.com/later"})
    built = client.post(f"/{secret}/issues/build", data={"csrf": csrf}, follow_redirects=False)
    assert built.status_code == 303
    assert client.app.state.matins.list_issues(secret)
    assert "insufficient_space" in client.get(f"/{secret}/settings").text


def test_disconnect_revokes_and_forgets(linked, monkeypatch):
    client, secret, csrf, _uploads = linked
    revoked: list[str] = []

    async def fake_revoke(refresh):
        revoked.append(refresh)

    monkeypatch.setattr(dropbox, "revoke", fake_revoke)
    client.post(f"/{secret}/settings/dropbox/disconnect", data={"csrf": csrf})
    assert revoked == ["refresh-1"]
    assert client.app.state.matins.get_dropbox(secret) is None
    assert "Connect Dropbox" in client.get(f"/{secret}/settings").text
