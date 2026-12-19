"""Sources to start a catalogue with, one click each.

A new catalogue is empty, and "paste a feed address" assumes the reader knows
what a feed is and which sites print well. These do: each was checked to
publish a working feed *and* to let Matins extract the whole article from its
page — not a teaser, a paywall notice or a 403. Re-check them now and then;
publishers move feeds and add walls.

Last checked 19 December 2026. Left out for printing badly from here: The
Guardian (403 to fetchers), Le Monde and The Economist (paywalled), Nature
(abstracts only), Hacker News (links, not articles).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Starter:
    title: str
    url: str
    blurb: str
    group: str


STARTERS: tuple[Starter, ...] = (
    Starter("BBC News", "https://feeds.bbci.co.uk/news/rss.xml",
            "Top stories, UK and world", "World news"),
    Starter("NPR News", "https://feeds.npr.org/1001/rss.xml",
            "US and world news from public radio", "World news"),
    Starter("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml",
            "World news with a Global South focus", "World news"),
    Starter("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index",
            "Technology, science and policy, in depth", "Technology"),
    Starter("The Verge", "https://www.theverge.com/rss/index.xml",
            "Tech news and reviews", "Technology"),
    Starter("Quanta Magazine", "https://www.quantamagazine.org/feed/",
            "Maths, physics, biology and computer science", "Science and ideas"),
    Starter("Aeon", "https://aeon.co/feed.rss",
            "Long essays on philosophy, science and culture", "Science and ideas"),
    Starter("The Atlantic", "https://www.theatlantic.com/feed/all/",
            "Politics, culture and long reads", "Science and ideas"),
    Starter("Internazionale", "https://www.internazionale.it/sitemaps/rss.xml",
            "Il meglio dei giornali di tutto il mondo", "Italiano"),
    Starter("Il Post", "https://www.ilpost.it/feed",
            "Notizie spiegate bene", "Italiano"),
    Starter("franceinfo", "https://www.francetvinfo.fr/titres.rss",
            "L'actualité en France et dans le monde", "Français"),
)


def grouped(exclude: set[str]) -> list[tuple[str, list[Starter]]]:
    """The starters not already subscribed, by group, in the order above."""
    groups: dict[str, list[Starter]] = {}
    for starter in STARTERS:
        if starter.url not in exclude:
            groups.setdefault(starter.group, []).append(starter)
    return list(groups.items())
