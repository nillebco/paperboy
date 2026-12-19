import io
from datetime import datetime

from ebooklib import epub
from lxml.html import fromstring, tostring
from PIL import Image
from test_matins import _csrf, _signup_without_readwise, client  # noqa: F401

from later_ink.matins import eink, front_page


def _image(fmt: str, size=(3000, 2000), mode="RGB", frames=1) -> bytes:
    buf = io.BytesIO()
    first = Image.new(mode, size, (10, 120, 200))
    if frames > 1:
        rest = [Image.new(mode, size, (200, 0, 0)) for _ in range(frames - 1)]
        first.save(buf, format=fmt, save_all=True, append_images=rest)
    else:
        first.save(buf, format=fmt)
    return buf.getvalue()


def test_eink_reencodes_webp_and_animation_and_scrubs_the_rest():
    doc = fromstring(
        "<div><p>a</p>"
        '<img src="images/c000-img0.webp">'
        '<img src="images/c000-img1.gif">'
        '<img src="https://github.com/x/robot.gif"> after'
        '<svg viewbox="0 0 16 16"><path d="M0 0"/></svg>'
        '<img src="images/c000-img2.png"></div>'
    )
    items = [
        epub.EpubItem(uid="c000-img0", file_name="images/c000-img0.webp",
                      media_type="image/webp", content=_image("WEBP")),
        epub.EpubItem(uid="c000-img1", file_name="images/c000-img1.gif",
                      media_type="image/gif", content=_image("GIF", (300, 200), "P", frames=3)),
        epub.EpubItem(uid="c000-img2", file_name="images/c000-img2.png",
                      media_type="image/png", content=b"not a png"),
    ]
    kept = eink.prepare(doc, items)
    html = tostring(doc).decode()

    assert [i.file_name for i in kept] == ["images/c000-img0.jpg", "images/c000-img1.png"]
    with Image.open(io.BytesIO(kept[0].content)) as im:
        assert im.mode == "L" and im.width <= eink.MAX_W and im.height <= eink.MAX_H
    with Image.open(io.BytesIO(kept[1].content)) as im:
        assert getattr(im, "n_frames", 1) == 1
    assert 'src="images/c000-img0.jpg"' in html
    assert "github.com" not in html and "<svg" not in html and "c000-img2" not in html
    assert "after" in html  # text after a dropped element survives


def _headlines(n=9):
    return [front_page.Headline(f"Headline number {i} with words", "Source", 1200) for i in range(n)]


def test_every_layout_renders_a_greyscale_page():
    hero = _image("JPEG", (1000, 563))
    for layout in front_page.LAYOUTS:
        jpg = front_page.render(
            _headlines(), datetime(2026, 12, 19),
            front_page.FrontPageOptions(name="Le Matin", layout=layout), hero=hero,
        )
        with Image.open(io.BytesIO(jpg)) as im:
            assert im.mode == "L" and im.size == (1200, 1800)


def test_settings_save_the_front_page_and_the_issue_uses_the_name(client):  # noqa: F811
    secret = _signup_without_readwise(client)
    csrf = _csrf(client, secret)
    resp = client.post(
        f"/{secret}/settings",
        data={"csrf": csrf, "schedule": "07:00", "timezone": "Europe/Paris", "enabled": "1",
              "cover_layout": "minimal", "cover_name": "Le Matin"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    delivery = client.app.state.matins.get_delivery(secret)
    assert delivery.cover_layout == "minimal"
    assert delivery.cover_name == "Le Matin"
    assert delivery.cover_reading_time is False  # unchecked box
    page = client.get(f"/{secret}/settings").text
    assert '<option value="minimal" selected>' in page

    client.post(f"/{secret}/save", json={"url": "https://example.com/later"})
    client.post(f"/{secret}/issues/build", data={"csrf": csrf})
    issue = client.app.state.matins.list_issues(secret)[0]
    assert issue.title.startswith("Le Matin — ")


def test_publication_name_is_bounded(client):  # noqa: F811
    secret = _signup_without_readwise(client)
    csrf = _csrf(client, secret)
    resp = client.post(
        f"/{secret}/settings",
        data={"csrf": csrf, "schedule": "07:00", "timezone": "Europe/Paris",
              "cover_name": "x" * 41},
    )
    assert resp.status_code == 400
