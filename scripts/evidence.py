"""Index verified public observations. Only the Discovery coordinator writes here."""

import hashlib
import ipaddress
import json
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qsl, unquote, urlsplit

from . import signal_sources, source_connectors

_FIELDS = {
    "id",
    "url",
    "family",
    "published",
    "observed",
    "geography",
    "fact",
    "baseline",
    "unit",
    "event",
}
_TRANSIENT = (
    "youtube.com",
    "youtube-nocookie.com",
    "youtu.be",
    "youtube.googleapis.com",
    "googlevideo.com",
    "ytimg.com",
    "reddit.com",
    "redd.it",
    "tiktok.com",
    "instagram.com",
    "x.com",
    "twitter.com",
)
_SECRET = re.compile(
    r"token|secret|password|signature|credential|api[-_]?key|^key$|^auth$|^sig$", re.IGNORECASE
)


def public_url(url):
    """Reject private, temporary and credentialed citations before persistence."""
    if not isinstance(url, str) or not url or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f]", url):
        return False
    try:
        split = urlsplit(url)
        host = (split.hostname or "").rstrip(".").lower()
        if split.scheme not in ("http", "https") or split.username is not None or not host:
            return False
        if split.port not in (None, 80, 443) or "%" in host:
            return False
        if any(
            host == d or host.endswith("." + d) for d in (*_TRANSIENT, "localhost", "local", "internal")
        ):
            return False
        try:
            if not ipaddress.ip_address(host).is_global:
                return False
        except ValueError:
            if "." not in host or host.rsplit(".", 1)[1].isnumeric() or ":" in host:
                return False
        for params in (split.query, split.fragment):
            if any(_SECRET.search(name) for name, _ in parse_qsl(params, keep_blank_values=True)):
                return False
    except ValueError:
        return False
    return True


def normalize(record, run):
    """Validate a verified observation and replace a worker-local ID with a content ID."""
    if not isinstance(record, dict) or set(record) != _FIELDS:
        raise ValueError("Unexpected evidence fields.")
    if any(not isinstance(value, str) or not value.strip() for value in record.values()):
        raise ValueError("Evidence fields must be nonempty strings.")
    item = {key: value.strip() for key, value in record.items()}
    if not public_url(item["url"]):
        raise ValueError("Use a permitted public source for this observation.")
    if item["family"] not in signal_sources.family_ids() | {"other", "unknown"}:
        raise ValueError("Unknown evidence family.")
    for key in ("observed", "published"):
        day = date.fromisoformat(item[key])
        if day.isoformat() != item[key] or day > date.fromisoformat(run["as_of"]):
            raise ValueError("Evidence dates must not exceed the run cutoff.")
    del item["id"]
    payload = json.dumps(item, sort_keys=True, ensure_ascii=False)
    if source_connectors.contains_secret(unquote(payload)):
        raise ValueError("Do not retain credentials.")
    item["id"] = "E" + hashlib.sha256(payload.encode()).hexdigest()[:24]
    return item


def setup(db):
    """Keep immutable facts apart from the scopes in which they were verified."""
    db.execute("""CREATE TABLE IF NOT EXISTS discovery_facts (
        id TEXT PRIMARY KEY, published TEXT NOT NULL, observed TEXT NOT NULL, data TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS discovery_checks (
        market TEXT NOT NULL, neutral_hash TEXT NOT NULL, scope TEXT NOT NULL,
        fact_id TEXT NOT NULL REFERENCES discovery_facts(id), checked TEXT NOT NULL,
        run_id INTEGER NOT NULL,
        PRIMARY KEY(market, neutral_hash, scope, fact_id)
    )""")
    db.execute("""CREATE INDEX IF NOT EXISTS discovery_recent
                  ON discovery_checks(market, neutral_hash, checked DESC)""")
    db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS discovery_text USING fts5(
        id UNINDEXED, description, tokenize='porter unicode61'
    )""")


def _market(run):
    key = " ".join(run["market"].casefold().split())
    countries = source_connectors.eu_countries(key)
    return ",".join(countries) if countries else key


def _now():
    return datetime.now(UTC)


def save(db, run, records):
    """Keep the original verification timestamp, including when a job resumes."""
    now = _now()
    for record in records:
        raw = dict(record)
        stamp = datetime.fromisoformat(raw.pop("checked")) if "checked" in raw else now
        if stamp.tzinfo is None or stamp > now:
            raise ValueError("Invalid verification timestamp.")
        checked = stamp.astimezone(UTC).isoformat(timespec="seconds")
        item = normalize(raw, run)
        encoded = json.dumps(item, ensure_ascii=False)
        new = db.execute(
            "INSERT OR IGNORE INTO discovery_facts VALUES(?,?,?,?)",
            (item["id"], item["published"], item["observed"], encoded),
        )
        if new.rowcount:
            description = " ".join(item[key] for key in ("event", "fact", "baseline"))
            db.execute("INSERT INTO discovery_text VALUES(?,?)", (item["id"], description))
        db.execute(
            """INSERT INTO discovery_checks VALUES (?,?,?,?,?,?)
               ON CONFLICT(market, neutral_hash, scope, fact_id) DO UPDATE SET
               checked=excluded.checked, run_id=excluded.run_id
               WHERE excluded.checked > discovery_checks.checked""",
            (_market(run), run["neutral_hash"], run["scope"], item["id"], checked, run["id"]),
        )


def freshness_days(family):
    return signal_sources.freshness_days(family)


def _expires(item, checked):
    days = freshness_days(item["family"])
    schedule = signal_sources._catalogue().get("publication_schedules", {})
    source = schedule.get(urlsplit(item["url"]).hostname, {})
    expiry = checked + timedelta(days=source.get("freshness_days", days))
    if source.get("next_release"):
        release = datetime.fromisoformat(source["next_release"]).astimezone(UTC)
        if checked < release:
            expiry = min(expiry, release)
    return expiry


def _matches(scope):
    """For a narrower selection, require the parent's observation to name this subject."""
    words = re.findall(r"\w+", scope.rsplit(" / ", 1)[-1].casefold())
    return " AND ".join(f'"{w}"' for w in words if w not in {"and", "of", "for", "the", "in"})


def reuse(db, run):
    """Return fresh dated context, scoped to this market, branch and neutral rules."""
    if run.get("refresh"):
        return []
    cutoff = date.fromisoformat(run["as_of"])
    start = cutoff - timedelta(days=run["lookback_days"])
    scope = run["scope"]
    now = _now()
    args = {
        "market": _market(run),
        "hash": run["neutral_hash"],
        "asof": cutoff.isoformat(),
        "start": start.isoformat(),
        "scope": scope,
        "all": signal_sources.ALL_INDUSTRIES,
        "match": _matches(scope) or '""',
    }
    # Keep descendants in their parent branch, never siblings selected just by keyword.
    rows = db.execute(
        """SELECT f.data, c.checked FROM discovery_checks c JOIN discovery_facts f ON f.id=c.fact_id
           WHERE c.market=:market AND c.neutral_hash=:hash
             AND f.published<=:asof AND f.observed<=:asof
             AND max(f.published,f.observed)>=:start AND substr(c.checked,1,10)<=:asof
             AND (c.scope=:scope OR :scope=:all OR instr(c.scope,:scope||' / ')=1 OR
                  ((instr(:scope,c.scope||' / ')=1 OR c.scope=:all)
                   AND f.id IN (SELECT id FROM discovery_text WHERE discovery_text MATCH :match)))
           ORDER BY c.scope=:scope DESC, c.checked DESC, f.published DESC, f.id""",
        args,
    )
    facts = {}
    counts = Counter()
    for data, checked in rows:
        item = json.loads(data)
        stamp = datetime.fromisoformat(checked)
        family = item["family"]
        if item["id"] in facts or counts[family] >= 3 or not stamp <= now < _expires(item, stamp):
            continue
        facts[item["id"]] = {**item, "checked": checked}
        counts[family] += 1
    return list(facts.values())
