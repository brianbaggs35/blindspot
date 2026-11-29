"""The CVE cache and the rules for using it.

A CVE is asked for from NVD (and from CIRCL when NVD cannot answer) at most once a day. What was
answered is kept, and when the network is off the kept answer is shown and marked stale. The
CISA KEV list and the EPSS scores are downloaded daily in bulk, with conditional requests, so
a day with no change costs one small request.
"""

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Final

import structlog
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cve.http import CircuitBreaker, Fetcher, SourceError, TokenBucket
from app.cve.schemas import CveOut, CvssOut, EpssOut, FeedOut, KevOut, MatchIn, SourceOut, StatusOut
from app.cve.sources import (
    CirclSource,
    EpssScore,
    EpssSource,
    Facts,
    KevEntry,
    KevSource,
    NvdSource,
    OsvSource,
)
from app.db.base import utc_now
from app.db.models import CveEpss, CveFeed, CveKev, CveRecord, CveSetting, FindingCve

log = structlog.get_logger()

FRESH: Final = timedelta(hours=24)
FEED_STALE: Final = timedelta(hours=36)
MAX_FETCH: Final = 5
MAX_MATCHES: Final = 25
FEEDS: Final = {"kev": "CISA Known Exploited Vulnerabilities", "epss": "FIRST EPSS scores"}
BULK_ROWS: Final = 2000


class Enrichment:
    """The sources, the clock and the rules, together. The tests give it fake sources."""

    def __init__(  # one collaborator per source, so a test can replace each
        self,
        *,
        nvd: NvdSource,
        circl: CirclSource,
        osv: OsvSource,
        kev: KevSource,
        epss: EpssSource,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self.nvd = nvd
        self.circl = circl
        self.osv = osv
        self.kev = kev
        self.epss = epss
        self._now = now

    @classmethod
    def build(cls) -> Enrichment:
        """The real thing: each service with the limits it states (NVD 5 calls in 30 seconds,
        50 with a key; the others are asked gently)."""

        def fetcher(name: str, limit: int, window: float) -> Fetcher:
            return Fetcher(name, TokenBucket(limit, window), CircuitBreaker(5, 300))

        return cls(
            nvd=NvdSource(fetcher("NVD", 5, 30)),
            circl=CirclSource(fetcher("CIRCL", 30, 60)),
            osv=OsvSource(fetcher("OSV", 60, 60)),
            kev=KevSource(fetcher("CISA KEV", 6, 60)),
            epss=EpssSource(fetcher("EPSS", 30, 60)),
        )

    # --- settings ----------------------------------------------------------------------------

    async def _use_saved_key(self, session: AsyncSession) -> None:
        row = await session.get(CveSetting, 1)
        self.nvd.key = row.nvd_api_key if row else None

    # --- one CVE -----------------------------------------------------------------------------

    async def _facts(self, cve_id: str) -> Facts | None:
        """NVD first; CIRCL when NVD does not know the CVE or cannot be reached."""
        failure: SourceError | None = None
        for source in (self.nvd, self.circl):
            try:
                found = await source.cve(cve_id)
            except SourceError as error:
                failure = failure or error
                continue
            if found is not None:
                return found
        if failure is not None:
            raise failure
        return None

    async def _store(self, session: AsyncSession, facts: Facts) -> CveRecord:
        row = CveRecord(
            cve_id=facts.cve_id,
            source=facts.source,
            description=facts.description,
            cvss_score=facts.cvss_score,
            cvss_vector=facts.cvss_vector,
            cvss_version=facts.cvss_version,
            severity=facts.severity,
            published=facts.published,
            modified=facts.modified,
            cpes=list(facts.cpes),
            fetched_at=self._now(),
        )
        return await session.merge(row)

    async def _fetch_missing(
        self, session: AsyncSession, ids: list[str], records: dict[str, CveRecord]
    ) -> dict[str, str]:
        """Ask for the CVEs that are not cached or are older than a day. What could not be done
        is said in words, per CVE."""
        problems: dict[str, str] = {}
        asked = 0
        now = self._now()
        for cve_id in ids:
            row = records.get(cve_id)
            if row is not None and now - row.fetched_at < FRESH:
                continue
            if asked >= MAX_FETCH:
                problems[cve_id] = "Not looked up yet: only a few CVEs are asked for at a time."
                continue
            asked += 1
            try:
                facts = await self._facts(cve_id)
            except SourceError as error:
                problems[cve_id] = f"{error}."
                continue
            if facts is None:
                problems[cve_id] = "No source has described this CVE."
            else:
                records[cve_id] = await self._store(session, facts)
        return problems

    async def _fetch_epss(
        self, session: AsyncSession, ids: list[str], scores: dict[str, CveEpss]
    ) -> list[str]:
        now = self._now()
        old = [one for one in ids if one not in scores or now - scores[one].fetched_at >= FRESH]
        if not old:
            return []
        try:
            found = await self.epss.scores(old)
        except SourceError as error:
            return [f"{error}."]
        for one in found:
            scores[one.cve_id] = await self._store_epss(session, one)
        return []

    async def _store_epss(self, session: AsyncSession, score: EpssScore) -> CveEpss:
        return await session.merge(
            CveEpss(
                cve_id=score.cve_id,
                epss=score.epss,
                percentile=score.percentile,
                score_date=score.day,
                fetched_at=self._now(),
            )
        )

    async def lookup(self, session: AsyncSession, ids: Iterable[str]) -> list[CveOut]:
        """Each CVE with its CVSS, KEV status and EPSS, from the cache, asking the sources for
        what is missing or old. Never raises for a source that is down: the answer is the cached
        data, marked stale, or a CVE that is not known yet."""
        wanted = list(dict.fromkeys(ids))
        if not wanted:
            return []
        await self._use_saved_key(session)
        records = {
            row.cve_id: row
            for row in await session.scalars(select(CveRecord).where(CveRecord.cve_id.in_(wanted)))
        }
        problems = await self._fetch_missing(session, wanted, records)
        scores = {
            row.cve_id: row
            for row in await session.scalars(select(CveEpss).where(CveEpss.cve_id.in_(wanted)))
        }
        epss_problems = await self._fetch_epss(session, wanted, scores)
        kev = {
            row.cve_id: row
            for row in await session.scalars(select(CveKev).where(CveKev.cve_id.in_(wanted)))
        }
        feeds = {row.name: row for row in await session.scalars(select(CveFeed))}
        return [
            self._view(
                one,
                record=records.get(one),
                kev=kev.get(one),
                score=scores.get(one),
                problem=problems.get(one),
                epss_problems=epss_problems,
                feeds=feeds,
            )
            for one in wanted
        ]

    def _view(  # the pieces a CVE is made from
        self,
        cve_id: str,
        *,
        record: CveRecord | None,
        kev: CveKev | None,
        score: CveEpss | None,
        problem: str | None,
        epss_problems: list[str],
        feeds: dict[str, CveFeed],
    ) -> CveOut:
        now = self._now()
        notes = [problem] if problem else []
        stale, aging = _aging(now, record, score)
        notes.extend(aging)
        if score is None and epss_problems:
            notes.append(f"No EPSS score yet: {epss_problems[0]}")
        list_stale, list_note = _kev_note(now, feeds.get("kev"))
        stale = stale or list_stale
        notes.extend(list_note)
        return CveOut(
            id=cve_id,
            known=record is not None,
            stale=stale,
            notes=notes,
            source=record.source if record else None,
            description=record.description if record else "",
            cvss=_cvss(record),
            published=record.published if record else None,
            modified=record.modified if record else None,
            cpes=list(record.cpes) if record else [],
            fetched_at=record.fetched_at if record else None,
            kev=_kev(kev),
            epss=EpssOut(
                score=float(score.epss), percentile=float(score.percentile), date=score.score_date
            )
            if score
            else None,
        )

    # --- a product and a version -------------------------------------------------------------

    async def match(self, session: AsyncSession, query: MatchIn) -> list[CveOut]:
        """The CVEs of a product and version: NVD by CPE name, and OSV too when an ecosystem is
        named. The most worrying come first: known exploited, then likely to be exploited, then
        by CVSS."""
        await self._use_saved_key(session)
        cpe = f"cpe:2.3:a:{query.vendor or '*'}:{query.product}:{query.version}:*:*:*:*:*:*:*"
        ids: list[str] = []
        failures: list[str] = []
        try:
            for facts in await self.nvd.matching(cpe):
                await self._store(session, facts)
                ids.append(facts.cve_id)
        except SourceError as error:
            failures.append(f"{error}.")
        if query.ecosystem:
            try:
                found = await self.osv.cves(query.product, query.ecosystem, query.version)
                ids.extend(one for one in found if one not in ids)
            except SourceError as error:
                failures.append(f"{error}.")
        if not ids and failures:
            raise SourceError(" ".join(failures))
        shown = await self.lookup(session, ids[:MAX_MATCHES])
        shown.sort(key=_worry, reverse=True)
        return shown

    # --- the bulk feeds ----------------------------------------------------------------------

    async def _feed(self, session: AsyncSession, name: str) -> CveFeed:
        row = await session.get(CveFeed, name)
        if row is None:
            row = CveFeed(name=name, row_count=0, error="")
            session.add(row)
        return row

    async def _refresh_kev(self, session: AsyncSession) -> CveFeed:
        feed = await self._feed(session, "kev")
        now = self._now()
        feed.checked_at = now
        try:
            download = await self.kev.catalog(feed.etag, feed.last_modified)
        except SourceError as error:
            feed.error = str(error)[:200]
            return feed
        if download.rows is not None:
            await session.execute(delete(CveKev))
            session.add_all(_kev_row(one) for one in download.rows)
            feed.row_count = len(download.rows)
        feed.etag, feed.last_modified = download.etag, download.last_modified
        feed.refreshed_at, feed.error = now, ""
        return feed

    async def _tracked(self, session: AsyncSession) -> list[str]:
        """The CVEs the app cares about: cached, KEV-listed, on a finding, or already scored."""
        found: set[str] = set()
        for column in (CveRecord.cve_id, CveKev.cve_id, FindingCve.cve_id, CveEpss.cve_id):
            found.update(await session.scalars(select(column).distinct()))
        return sorted(found)

    async def _refresh_epss(self, session: AsyncSession) -> CveFeed:
        feed = await self._feed(session, "epss")
        now = self._now()
        feed.checked_at = now
        try:
            download = await self.epss.bulk(feed.etag, feed.last_modified)
        except SourceError as error:
            feed.error = str(error)[:200]
            return feed
        if download.rows is not None:
            tracked = set(await self._tracked(session))
            wanted = [one for one in download.rows if one.cve_id in tracked]
            for start in range(0, len(wanted), BULK_ROWS):
                await session.execute(_upsert_epss(wanted[start : start + BULK_ROWS], now))
            feed.row_count = len(download.rows)
        feed.etag, feed.last_modified = download.etag, download.last_modified
        feed.refreshed_at, feed.error = now, ""
        return feed

    async def refresh(self, session: AsyncSession) -> list[FeedOut]:
        """Download the KEV list and the EPSS scores (a request that says nothing changed when
        nothing did). A feed that fails keeps its old data and says why."""
        kev = await self._refresh_kev(session)
        epss = await self._refresh_epss(session)
        return [self._feed_out(kev), self._feed_out(epss)]

    def _feed_out(self, row: CveFeed | None, name: str | None = None) -> FeedOut:
        now = self._now()
        key = row.name if row else (name or "")
        stale = row is None or row.refreshed_at is None or now - row.refreshed_at >= FEED_STALE
        return FeedOut(
            name=key,
            label=FEEDS.get(key, key),
            refreshed_at=row.refreshed_at if row else None,
            checked_at=row.checked_at if row else None,
            rows=row.row_count if row else 0,
            error=row.error if row else "",
            stale=stale,
        )

    async def status(self, session: AsyncSession) -> StatusOut:
        feeds = {row.name: row for row in await session.scalars(select(CveFeed))}
        setting = await session.get(CveSetting, 1)
        sources = [
            SourceOut(name=one.fetcher.name, paused=one.fetcher.breaker.is_open)
            for one in (self.nvd, self.circl, self.osv, self.kev, self.epss)
        ]
        return StatusOut(
            feeds=[self._feed_out(feeds.get(name), name) for name in FEEDS],
            sources=sources,
            nvd_key=bool(setting and setting.nvd_api_key),
            nvd_key_last4=setting.key_last4 if setting else None,
        )


# --- helpers ---------------------------------------------------------------------------------


def _aging(
    now: datetime, record: CveRecord | None, score: CveEpss | None
) -> tuple[bool, list[str]]:
    """Whether the kept record or score is older than it should be, and what to say about it."""
    notes: list[str] = []
    if record is not None and now - record.fetched_at >= FRESH:
        notes.append(f"The description and CVSS score are from {_ago(now - record.fetched_at)}.")
    if score is not None and now - score.fetched_at >= FRESH:
        notes.append(f"The EPSS score is from {_ago(now - score.fetched_at)}.")
    return bool(notes), notes


def _kev_note(now: datetime, feed: CveFeed | None) -> tuple[bool, list[str]]:
    if feed is None or feed.refreshed_at is None:
        return False, [
            "The CISA KEV list has not been downloaded yet, so exploitation status is unknown."
        ]
    if now - feed.refreshed_at >= FEED_STALE:
        return True, [f"The CISA KEV list is from {_ago(now - feed.refreshed_at)}."]
    return False, []


def _ago(delta: timedelta) -> str:
    # Only ever asked of something older than a day.
    return f"{delta.days} day{'s' if delta.days != 1 else ''} ago"


def _cvss(record: CveRecord | None) -> CvssOut | None:
    if record is None or record.cvss_score is None or record.cvss_vector is None:
        return None
    return CvssOut(
        score=float(record.cvss_score),
        vector=record.cvss_vector,
        version=record.cvss_version or "",
        severity=record.severity,
    )


def _kev(row: CveKev | None) -> KevOut | None:
    if row is None:
        return None
    return KevOut(
        vendor=row.vendor,
        product=row.product,
        name=row.name,
        added=row.added,
        due=row.due,
        ransomware=row.ransomware,
        action=row.action,
    )


def _kev_row(entry: KevEntry) -> CveKev:
    return CveKev(
        cve_id=entry.cve_id,
        vendor=entry.vendor,
        product=entry.product,
        name=entry.name,
        added=entry.added,
        due=entry.due,
        ransomware=entry.ransomware,
        action=entry.action,
    )


def _upsert_epss(rows: list[EpssScore], when: datetime):
    statement = insert(CveEpss).values(
        [
            {
                "cve_id": one.cve_id,
                "epss": one.epss,
                "percentile": one.percentile,
                "score_date": one.day,
                "fetched_at": when,
            }
            for one in rows
        ]
    )
    return statement.on_conflict_do_update(
        index_elements=[CveEpss.cve_id],
        set_={
            "epss": statement.excluded.epss,
            "percentile": statement.excluded.percentile,
            "score_date": statement.excluded.score_date,
            "fetched_at": statement.excluded.fetched_at,
        },
    )


def _worry(one: CveOut) -> tuple[int, float, float]:
    """What to read first: exploited in the wild, then the chance of it, then the CVSS score."""
    return (
        1 if one.kev else 0,
        one.epss.score if one.epss else 0.0,
        one.cvss.score if one.cvss else 0.0,
    )
