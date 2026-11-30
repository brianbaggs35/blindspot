"""b.params: hidden parameters and paths found by comparing answers, from canned pages."""

from collections.abc import Callable, Mapping
from urllib.parse import parse_qsl, urlsplit

import pytest

from app.tools.analyzers import HANDLERS, Fetched, FetchError
from app.tools.analyzers import discovery as discovery_tool
from app.tools.analyzers.discovery import (
    BATCH,
    PARAMETERS,
    PATHS,
    Budget,
    differs,
    find_parameters,
    find_paths,
    marker,
    with_query,
)

SITE = "https://app.example.com/shop"
BODY = "<html>" + "welcome " * 100 + "</html>"


def answer(url: str, body: str = BODY, status: int = 200, **headers: str) -> Fetched:
    return Fetched(url, status, tuple(headers.items()), body.encode())


class Site:
    """A fetcher whose page reads some parameters."""

    def __init__(
        self,
        reads: Mapping[str, str] = {},  # never changed
        reflects: tuple[str, ...] = (),
        flaky: bool = False,
        down: bool = False,
    ) -> None:
        self.reads = reads
        self.reflects = reflects
        self.flaky = flaky
        self.down = down
        self.requests = 0

    async def get(self, url: str, headers: Mapping[str, str] | None = None) -> Fetched:
        assert headers is None
        self.requests += 1
        if self.down:
            raise FetchError("down")
        query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
        body = BODY + ("x" * self.requests * 200 if self.flaky else "")
        for name in self.reflects:
            if name in query:
                body += f"<p>{query[name]}</p>"
        for name, extra in self.reads.items():
            if name in query:
                body += extra
        return answer(url, body)


async def test_a_parameter_the_page_reads_is_found_among_many() -> None:
    site = Site(reads={"debug": "<pre>trace</pre>" + "t" * 400})
    result = await find_parameters(SITE, site, Budget(100))
    assert [i.title for i in result.issues] == [
        "The page answers to a parameter that is not in it: debug"
    ]
    assert result.issues[0].tags == ["parameter-discovery", "changed"]
    # two for the noise check, one for each batch, and the halving down to the one name
    assert site.requests < 40
    assert result.http[0].input == "debug"


async def test_a_parameter_that_is_repeated_back_is_said_to_be_reflected() -> None:
    site = Site(reflects=("q", "redirect"))
    result = await find_parameters(SITE, site, Budget(200))
    assert {(i.title.rsplit(": ", 1)[1], i.severity.value) for i in result.issues} == {
        ("q", "low"),
        ("redirect", "low"),
    }
    assert all("reflected" in i.tags for i in result.issues)


async def test_a_page_that_finds_nothing_says_nothing() -> None:
    result = await find_parameters(SITE, Site(), Budget(100))
    assert (result.issues, result.warnings) == ([], [])
    assert result.http[0].input is None


async def test_a_page_that_changes_by_itself_cannot_be_measured() -> None:
    result = await find_parameters(SITE, Site(flaky=True), Budget(100))
    assert result.issues == []
    assert result.warnings == ["The page changes by itself, so changes cannot be told from noise."]


async def test_a_page_that_cannot_be_reached_is_said_so() -> None:
    result = await find_parameters(SITE, Site(down=True), Budget(100))
    assert result.warnings == ["down"]
    assert (await find_paths(SITE, Site(down=True), Budget(100))).warnings == ["down"]


async def test_the_request_limit_is_kept_and_said() -> None:
    site = Site(reads={"debug": "d" * 500, "admin": "a" * 700, "id": "i" * 900})
    result = await find_parameters(SITE, site, Budget(5))
    assert site.requests == 5
    assert "Stopped at the request limit; not every name was tried." in result.warnings


async def test_a_request_that_fails_in_the_middle_is_noted_and_the_search_goes_on() -> None:
    class Fails(Site):
        async def get(self, url: str, headers: Mapping[str, str] | None = None) -> Fetched:
            if self.requests >= 2 and "bsm000x" in url:
                self.requests += 1
                raise FetchError("reset")
            return await super().get(url, headers)

    result = await find_parameters(SITE, Fails(), Budget(100))
    assert "reset" in result.warnings


async def test_every_name_is_tried_once_in_batches() -> None:
    site = Site()
    await find_parameters(SITE, site, Budget(1000))
    assert site.requests == 2 + -(-len(set(PARAMETERS)) // BATCH)


class Paths:
    """A site with some files, and a policy for names it does not have."""

    def __init__(self, files: Mapping[str, Fetched | FetchError], soft_404: bool = False) -> None:
        self.files = files
        self.soft_404 = soft_404
        self.requests: list[str] = []

    async def get(self, url: str, headers: Mapping[str, str] | None = None) -> Fetched:
        self.requests.append(url)
        found = self.files.get(urlsplit(url).path.removeprefix("/shop/"))
        if isinstance(found, FetchError):
            raise found
        if found is not None:
            return found
        return answer(url, "no such page", 200 if self.soft_404 else 404)


async def test_files_that_answer_are_listed_and_the_ones_that_leak_are_flagged() -> None:
    url = "https://app.example.com/shop/"
    site = Paths(
        {
            ".env": answer(url + ".env", "SECRET=1", content_type="text/plain"),
            "admin": answer(url + "admin", "", 302, location="/login"),
            "readme.html": answer(url + "readme.html", "hi"),
            ".git/HEAD": answer(url + ".git/HEAD", "", 200),  # empty: nothing to read
        }
    )
    result = await find_paths(SITE, site, Budget(300))
    assert {(r.input, r.status) for r in result.http} == {
        (".env", 200),
        ("admin", 302),
        ("readme.html", 200),
        (".git/HEAD", 200),
    }
    assert [i.title for i in result.issues] == ["A file that should not be public answers: /.env"]
    assert next(r for r in result.http if r.input == "admin").redirect == "/login"
    assert len(site.requests) == 1 + len(PATHS)


async def test_a_site_that_answers_everything_does_not_make_every_path_real() -> None:
    site = Paths(
        {".env": answer("https://app.example.com/shop/.env", "SECRET=1\n" * 20)}, soft_404=True
    )
    result = await find_paths(SITE, site, Budget(300))
    assert [r.input for r in result.http] == [".env"]


async def test_a_path_that_fails_is_noted_and_the_limit_is_said() -> None:
    site = Paths({"admin": FetchError("reset")})
    result = await find_paths(SITE, site, Budget(300))
    assert result.warnings == ["admin: reset"]
    limited = await find_paths(SITE, Paths({}), Budget(4))
    assert limited.warnings == ["Stopped at the request limit; not every path was tried."]


def test_small_changes_of_length_are_not_changes() -> None:
    base = answer("u", "x" * 1000)
    assert not differs(base, answer("u", "x" * 1010))
    assert differs(base, answer("u", "x" * 1100))
    assert differs(base, answer("u", "x" * 1000, status=500))


def test_the_address_keeps_its_query_and_gets_more() -> None:
    assert with_query("https://a.example", {"a": "1"}) == "https://a.example/?a=1"
    assert with_query("https://a.example/p?x=1#f", {"a": "1"}) == "https://a.example/p?x=1&a=1"
    assert marker(7) == "bsm007x"


async def test_the_handler_takes_the_mode_and_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, int]] = []

    def fake(name: str) -> Callable[..., object]:
        async def find(url: str, fetcher: object, budget: Budget) -> str:
            seen.append((name, budget.left))
            return name

        return find

    monkeypatch.setattr(discovery_tool, "find_parameters", fake("parameters"))
    monkeypatch.setattr(discovery_tool, "find_paths", fake("paths"))
    assert HANDLERS["discovery"] is discovery_tool.run
    run = discovery_tool.run
    assert await run({"url": SITE}, Site()) == "parameters"  # type: ignore[comparison-overlap]
    assert await run({"url": SITE, "mode": "paths", "max_requests": 50}, Site()) == "paths"  # type: ignore[comparison-overlap]
    assert await run({"url": SITE, "max_requests": 9999}, Site()) == "parameters"  # type: ignore[comparison-overlap]
    assert seen == [("parameters", 100), ("paths", 50), ("parameters", 300)]
