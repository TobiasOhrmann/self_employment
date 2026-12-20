"""Short-lived public leads for Discovery. A failed lookup never blocks web research."""

import hashlib
import json
import os
import re
import threading
import time
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from queue import Empty, Queue
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

SECRET_NAMES = ("OPENALEX_API_KEY", "YOUTUBE_API_KEY")
_BUDGET = 5.0
_LIMIT = 3
_EU = {
    "AT": ("AUT", "austria"),
    "BE": ("BEL", "belgium"),
    "BG": ("BGR", "bulgaria"),
    "HR": ("HRV", "croatia"),
    "CY": ("CYP", "cyprus"),
    "CZ": ("CZE", "czechia", "czech republic"),
    "DK": ("DNK", "denmark"),
    "EE": ("EST", "estonia"),
    "FI": ("FIN", "finland"),
    "FR": ("FRA", "france"),
    "DE": ("DEU", "germany", "deutschland"),
    "GR": ("GRC", "greece"),
    "HU": ("HUN", "hungary"),
    "IE": ("IRL", "ireland"),
    "IT": ("ITA", "italy"),
    "LV": ("LVA", "latvia"),
    "LT": ("LTU", "lithuania"),
    "LU": ("LUX", "luxembourg"),
    "MT": ("MLT", "malta"),
    "NL": ("NLD", "netherlands", "the netherlands"),
    "PL": ("POL", "poland"),
    "PT": ("PRT", "portugal"),
    "RO": ("ROU", "romania"),
    "SK": ("SVK", "slovakia"),
    "SI": ("SVN", "slovenia"),
    "ES": ("ESP", "spain"),
    "SE": ("SWE", "sweden"),
}


def eu_countries(market):
    """Return ISO alpha-2 codes for the EU member states in this market."""
    name = " ".join(market.casefold().split())
    if name in {"european union", "eu", "eu27", "eu-27"}:
        return tuple(_EU)
    return tuple(
        code for code, (alpha3, *names) in _EU.items() if name.upper() in (code, alpha3) or name in names
    )


def ted_market(market):
    """Only request TED records for the EU or a specified member state."""
    return bool(eu_countries(market))


def market_matches(target, market):
    if target == "EU":
        return ted_market(market)
    if target == "US":
        return market.strip().casefold() in {"us", "usa", "united states", "united states of america"}
    return target == "global"


def contains_secret(value):
    keys = (os.getenv(k, "").strip() for k in SECRET_NAMES)
    return any(key and key in value for key in keys)


def _public_source(name):
    # Only from versioned local configuration. Never use scout links as endpoints.
    from . import signal_sources

    registry = "public_feeds" if name.startswith("feed:") else "public_apis"
    return signal_sources._catalogue()[registry].get(name.removeprefix("feed:"))


def configured(connector):
    """Check local readiness only. A present key is not proof of API access."""
    return (
        connector in ("ted", "openalex")
        or bool(_public_source(connector))
        or (connector == "youtube" and bool(os.getenv("YOUTUBE_API_KEY", "").strip()))
    )


def fingerprint():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _read(url, *, body=None, headers=None, xml=False):
    accept = "application/rss+xml, application/atom+xml, application/xml" if xml else "application/json"
    request = Request(url, headers={"Accept": accept})
    if body is not None:
        request.data = json.dumps(body).encode()
        request.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        # Credentials stay out of query strings and redirect requests.
        request.add_unredirected_header(name, value)
    with urlopen(request, timeout=_BUDGET) as response:
        limit = 2_000_000 if xml else 512_000
        raw = response.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Oversized API response.")
    return raw if xml else json.loads(raw)


def _lead(url, title, date):
    if not isinstance(title, str) or not title.strip() or not isinstance(date, str):
        raise ValueError("Missing title or date.")
    return {
        "url": url,
        "title": " ".join(title.split())[:180],
        "date": datetime.strptime(date[:10], "%Y-%m-%d").date().isoformat(),
    }


def _ted(topic, market, start, today):
    countries = " ".join(_EU[code][0] for code in eu_countries(market))
    query = (
        f'notice-title ~ "{topic}" AND place-of-performance IN ({countries}) '
        f"AND publication-date >= {start:%Y%m%d} AND publication-date <= {today:%Y%m%d} "
        "SORT BY publication-date DESC"
    )
    data = _read(
        "https://api.ted.europa.eu/v3/notices/search",
        body={
            "query": query,
            "fields": ["publication-number", "publication-date", "notice-title"],
            "scope": "ALL",
            "page": 1,
            "limit": _LIMIT,
        },
    )
    return data["notices"]


def _notice(item):
    number = item["publication-number"]
    if not re.fullmatch(r"[0-9]{1,10}-[0-9]{4}", number):
        raise ValueError("Invalid TED notice.")
    title = item["notice-title"]
    if isinstance(title, dict):
        title = title.get("eng") or next(iter(title.values()), None)
    return _lead(f"https://ted.europa.eu/en/notice/-/detail/{number}", title, item["publication-date"])


def _openalex(topic, market, start, today):
    filters = f"from_publication_date:{start},to_publication_date:{today},is_retracted:false"
    # A study performed abroad may change local capabilities. Assess geographical
    # applicability when verifying the claim rather than filtering on affiliation.
    params = urlencode(
        {
            "search": topic,
            "filter": filters,
            "per_page": _LIMIT,
            "select": "id,doi,title,publication_date",
        }
    )
    key = os.getenv("OPENALEX_API_KEY", "").strip()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return _read(f"https://api.openalex.org/works?{params}", headers=headers)["results"]


def _paper(item):
    url = item.get("doi") or ""
    if len(url) > 300 or not re.fullmatch(r"https://doi\.org/10\.[0-9]+/[^\s?#]+", url):
        url = item["id"]
        if not re.fullmatch(r"https://openalex\.org/W[0-9]{1,20}", url):
            raise ValueError("Invalid OpenAlex identifier.")
    return _lead(url, item["title"], item["publication_date"])


def _youtube(topic, market, start, today):
    countries = eu_countries(market)
    params = {
        "part": "snippet",
        "type": "video",
        "q": f"{topic} {market}",
        "publishedAfter": f"{start}T00:00:00Z",
        "maxResults": _LIMIT,
        "fields": "items(id/videoId)",
    }
    params["publishedBefore"] = f"{today + timedelta(days=1)}T00:00:00Z"
    if len(countries) == 1:
        params["regionCode"] = countries[0]
    headers = {"X-Goog-Api-Key": os.environ["YOUTUBE_API_KEY"].strip()}
    return _read(
        f"https://youtube.googleapis.com/youtube/v3/search?{urlencode(params)}", headers=headers
    )["items"]


def _video(item):
    video_id = item["id"]["videoId"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Invalid YouTube video.")
    return {"url": f"https://www.youtube.com/watch?v={video_id}"}


def _federal_register(topic, market, start, today):
    params = urlencode(
        {
            "conditions[term]": topic,
            "conditions[publication_date][gte]": start.isoformat(),
            "conditions[publication_date][lte]": today.isoformat(),
            "per_page": _LIMIT,
            "order": "newest",
        }
    )
    endpoint = _public_source("federal_register")["url"]
    return _read(f"{endpoint}?{params}")["results"]


def _document(item):
    return _lead(item["html_url"], item["title"], item["publication_date"])


def _feed_item(entry):
    def field(name):
        return (entry.findtext("{*}" + name) or "").strip()

    stamp = field("published") or field("updated") or field("pubDate") or field("date")
    if not stamp:
        raise ValueError("Missing release date.")
    if not re.match(r"\d{4}-\d\d-\d\d", stamp):
        stamp = parsedate_to_datetime(stamp).date().isoformat()
    link = field("link")
    if not link:
        link = next(
            (
                node.get("href")
                for node in entry.findall("{*}link")
                if node.get("rel", "alternate") == "alternate"
            ),
            None,
        )
    return _lead(link, field("title"), stamp)


def _feed(name, topic, start, today):
    """RSS 2.0 and Atom release titles are temporary discovery leads."""
    endpoint = _public_source(name)["url"]
    if urlsplit(endpoint).scheme != "https":
        raise ValueError("Use HTTPS endpoints for public feeds.")
    raw = _read(endpoint, xml=True)
    if b"\x00" in raw or re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", raw, re.IGNORECASE):
        raise ValueError("Unsupported XML declarations.")
    root = ElementTree.fromstring(raw)
    if root.tag.rsplit("}", 1)[-1] not in {"rss", "feed", "RDF"}:
        raise ValueError("Unrecognized feed.")
    terms = {
        w for w in re.findall(r"\w+", topic.casefold()) if len(w) > 2 and w not in {"the", "and", "for"}
    }
    by_link = {}
    for entry in root.findall(".//{*}item") + root.findall(".//{*}entry"):
        try:
            item = _feed_item(entry)
            words = re.findall(r"\w+", item["title"].casefold())
            weight = len(terms.intersection(words))
            if weight and start.isoformat() <= item["date"] <= today.isoformat():
                by_link[item["url"]] = (weight, item)
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    ranked = sorted(by_link.values(), key=lambda pair: (pair[0], pair[1]["date"]), reverse=True)
    return [item for _, item in ranked[:_LIMIT]]


_PROVIDERS = {
    "ted": (_ted, _notice),
    "openalex": (_openalex, _paper),
    "youtube": (_youtube, _video),
    "federal_register": (_federal_register, _document),
}


def _result(status, reason, leads=None):
    return {"status": status, "reason": reason, "leads": leads or []}


def _fetch(name, topic, market, start, today):
    try:
        if name.startswith("feed:"):
            rows = _feed(name, topic, start, today)
            parse = dict
        else:
            fetch, parse = _PROVIDERS[name]
            rows = fetch(topic, market, start, today)
        if not isinstance(rows, list):
            raise TypeError("Invalid API collection.")
        if not rows:
            return _result("empty", "No matches for this query.")
        leads = []
        for item in rows[:_LIMIT]:
            try:
                lead = parse(item)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if name != "youtube":
                from .evidence import public_url

                if (
                    not public_url(lead["url"])
                    or not start.isoformat() <= lead["date"] <= today.isoformat()
                ):
                    continue
            leads.append(lead)
        # Reject reflected credentials even in otherwise valid API records.
        if not leads or contains_secret(str(leads)):
            raise ValueError("Unusable response.")
        return _result("found", "Unverified leads for web research.", leads)
    except HTTPError as exc:
        exc.close()
        if exc.code in (401, 403, 429):
            return _result("restricted", "Access or quota restricted.")
        return _result("unavailable", "Request failed.")
    except (
        OSError,
        HTTPException,
        TypeError,
        KeyError,
        ValueError,
        RecursionError,
        OverflowError,
        ElementTree.ParseError,
    ):
        # Diagnostics from optional providers can contain credentials and response content.
        return _result("unavailable", "Request failed or returned unusable data.")


def lookup(scope, market, connectors, stop, *, lookback_days=365, as_of=None):
    """Fetch once per selected provider. Do not retain or log the returned leads."""
    deadline = time.monotonic() + _BUDGET
    today = date.fromisoformat(as_of) if as_of else datetime.now(UTC).date()
    start = today - timedelta(days=lookback_days)
    topic = " ".join(re.findall(r"\w+", scope.split(" / ")[-1]))[:160]
    results = dict.fromkeys(connectors)
    if any(
        not (name.startswith("feed:") and _public_source(name))
        for name in results.keys() - _PROVIDERS.keys()
    ):
        raise ValueError("Unknown source connector.")
    completed = Queue()

    def run(name):
        if not stop.is_set() and time.monotonic() < deadline:
            completed.put((name, _fetch(name, topic, market, start, today)))

    pending = set()
    for name in results:
        if not configured(name):
            results[name] = _result("restricted", "Optional YouTube API key is absent.")
        elif name == "ted" and not ted_market(market):
            results[name] = _result("restricted", "TED lookups require an EU market.")
        elif (source := _public_source(name)) and not market_matches(source["market"], market):
            results[name] = _result("restricted", "This source does not cover the requested market.")
        elif not topic:
            results[name] = _result("unavailable", "No search topic.")
        else:
            pending.add(name)
            # A socket timeout does not bound DNS or a slow stream. Do not join stalled
            # requests on cancellation, deadline or CLI exit.
            threading.Thread(target=run, args=(name,), daemon=True).start()
    while pending and not stop.is_set():
        left = deadline - time.monotonic()
        if left <= 0:
            break
        try:
            name, result = completed.get(timeout=min(0.05, left))
        except Empty:
            continue
        results[name] = result
        pending.remove(name)
    for name in pending:
        results[name] = _result("unavailable", "Cancelled." if stop.is_set() else "Lookup timed out.")
    return results
