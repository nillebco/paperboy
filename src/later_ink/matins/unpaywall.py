"""Open-access copies, from Unpaywall.

One question, one answer: given a DOI, is there a free copy of this paper
somewhere other than the publisher's paywall, and where is it.

What this deliberately does NOT do is fetch that copy. Most of what Unpaywall
finds is a PDF, and this app prints EPUBs built from HTML; a link the reader can
open on a device that handles PDFs (or that routes to PMC's HTML) is worth more
than a feature that downloads a file it cannot turn into a page. The link rides
along with the article and tells the reader where the paper lives, which is the
part the paywall was hiding.

Two things shape the rest of the design:

  * Every lookup tells a third party which DOIs this instance's users read. So
    it is off unless an operator sets UNPAYWALL_EMAIL and a feed opts in, and a
    DOI is disclosed once rather than every morning — the cache is not an
    optimisation here, it is the privacy story.
  * A "closed" answer is not permanent. Embargoes lift, so a negative is cached
    for a month and re-asked; a positive is not re-asked at all, because the
    copies it points at are the durable ones (a repository that keeps them).
"""

import json
import logging
import time
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from ..fetch import fetch_bytes
from . import config

logger = logging.getLogger(__name__)

API = "https://api.unpaywall.org/v2/"

# How long "nothing open" is believed. Long enough to keep the API quiet, short
# enough that a paper coming out of its embargo appears. A positive answer never
# needs refreshing on this timescale, but one column serves both, and a stale
# link that 404s costs the reader a click.
RECHECK_AFTER = 30 * 86400


@dataclass(frozen=True)
class OaCopy:
    """Where a free copy of a paper is, preferring something an e-reader can open.

    `landing` is an HTML page (PMC, a repository, an abstract) and wins when it
    exists: a PDF on a six-inch screen is a bad reading experience even when it
    downloads. `pdf` is what is left when a repository serves only the file.
    """

    landing: str | None = None
    pdf: str | None = None

    @property
    def url(self) -> str | None:
        return self.landing or self.pdf

    @property
    def is_pdf(self) -> bool:
        return bool(self.pdf and not self.landing)


async def lookup(store, doi: str, *, timeout: float | None = None) -> OaCopy | None:
    """The open copy of `doi`, or None. Never raises: a paywalled article with no
    link is the ordinary case, and a lookup failure must not cost the article."""
    doi = (doi or "").strip().lower()
    email = config.get_unpaywall_email()
    if not doi or not email:
        return None

    cached = store.get_oa(doi)
    if cached is not None and not _stale(cached):
        return _copy_of(cached)

    url = f"{API}{quote(doi, safe='/')}?email={quote(email)}"
    try:
        async with httpx.AsyncClient() as client:
            result = await fetch_bytes(
                client,
                url,
                timeout=timeout or config.get_feed_fetch_timeout(),
                max_bytes=config.get_feed_max_bytes(),
                allowed_types=frozenset({"application/json", "text/json"}),
            )
    except Exception:  # noqa: BLE001 - see the docstring: this is never fatal
        logger.warning("unpaywall lookup failed for %s", doi, exc_info=True)
        result = None
    if result is None:
        # A transient failure keeps whatever was known: an unreachable API is not
        # evidence that the paper was never open.
        return _copy_of(cached) if cached is not None else None

    try:
        data = json.loads(result[0])
    except ValueError:
        logger.warning("unpaywall returned non-JSON for %s", doi)
        return _copy_of(cached) if cached is not None else None

    copy = best_copy(data)
    store.put_oa(doi, copy)
    return copy


def best_copy(data: dict) -> OaCopy | None:
    """The copy worth linking to, or None.

    Publisher locations are skipped on purpose. For a hybrid journal Unpaywall
    reports the article page as open, and that page is the one the caller
    already fetched: it says "there is a free copy" and hands back the same
    paywall, or the abstract it had. A repository copy is a different document
    and therefore the only thing this feature has to add.
    """
    locations = data.get("oa_locations") or []
    if not locations and data.get("best_oa_location"):
        locations = [data["best_oa_location"]]

    shared = [
        loc
        for loc in locations
        if isinstance(loc, dict) and (loc.get("host_type") or "").lower() != "publisher"
    ]
    for wanted in ("landing", "pdf"):
        for loc in shared:
            if wanted == "landing" and loc.get("url_for_landing_page"):
                return OaCopy(landing=loc["url_for_landing_page"], pdf=loc.get("url_for_pdf"))
            if wanted == "pdf" and loc.get("url_for_pdf"):
                return OaCopy(pdf=loc["url_for_pdf"])
    return None


def _stale(row) -> bool:
    return time.time() - row.checked_at >= RECHECK_AFTER


def _copy_of(row) -> OaCopy | None:
    if row is None:
        return None
    copy = OaCopy(landing=row.landing, pdf=row.pdf)
    return copy if copy.url else None
