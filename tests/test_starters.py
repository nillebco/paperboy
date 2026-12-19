from test_matins import _csrf, _signup_without_readwise, client  # noqa: F401

from later_ink.matins import starters


def test_starters_have_unique_https_feeds():
    urls = [s.url for s in starters.STARTERS]
    assert len(urls) == len(set(urls))
    assert all(url.startswith("https://") for url in urls)


def test_grouped_skips_subscribed_and_empty_groups():
    italian = {s.url for s in starters.STARTERS if s.group == "Italiano"}
    groups = dict(starters.grouped(italian))
    assert "Italiano" not in groups
    assert "World news" in groups


def test_an_empty_catalogue_is_offered_starters_with_one_click_add(client):
    secret = _signup_without_readwise(client)
    page = client.get(f"/{secret}/feeds")
    assert "Suggested sources" in page.text
    assert "Internazionale" in page.text
    assert 'value="https://feeds.arstechnica.com/arstechnica/index"' in page.text
    assert f'href="/{secret}/feeds/guide"' in page.text


def test_the_feed_guide_renders(client):
    secret = _signup_without_readwise(client)
    page = client.get(f"/{secret}/feeds/guide")
    assert page.status_code == 200
    assert "What a feed is" in page.text
    assert "OPML" in page.text
