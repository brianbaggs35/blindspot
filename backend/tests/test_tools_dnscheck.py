"""b.dns: records and takeovers from canned answers. No network anywhere."""

import re
from collections.abc import Mapping

import dns.asyncresolver
import dns.exception
import dns.resolver
import pytest

from app.tools.analyzers import HANDLERS, dnscheck
from app.tools.analyzers.dnscheck import (
    Answer,
    Records,
    analyze,
    dmarc_issues,
    spf_issues,
    takeover_service,
)
from app.tools.parsers.schema import Severity


def zone(**answers: Answer):
    """A resolver that knows these answers, keyed `name|TYPE` (a dot in a name is `_`)."""
    table = {re.sub(r"(?<!^)_", ".", key): value for key, value in answers.items()}

    async def query(name: str, record_type: str) -> Answer:
        return table.get(f"{name}|{record_type}") or Answer("nodata")

    return query


def txt(*lines: str) -> Answer:
    return Answer("ok", tuple(f'"{line}"' for line in lines))


async def test_a_healthy_domain_has_nothing_to_report() -> None:
    query = zone(
        **{
            "example_com|A": Answer("ok", ("93.184.216.34",)),
            "example_com|CAA": Answer("ok", ('0 issue "letsencrypt.org"',)),
            "example_com|MX": Answer("ok", ("10 mail.example.com.",)),
            "example_com|TXT": txt("v=spf1 mx -all"),
            "_dmarc_example_com|TXT": txt("v=DMARC1; p=reject"),
        }
    )
    result = await analyze("example.com", query)
    assert result.issues == []
    assert [h.address for h in result.hosts] == ["93.184.216.34"]


async def test_mail_rules_are_checked_when_the_domain_takes_mail() -> None:
    query = zone(
        **{
            "example_com|A": Answer("ok", ("1.2.3.4",)),
            "example_com|MX": Answer("ok", ("10 mail.example.com.",)),
        }
    )
    titles = {i.title for i in (await analyze("example.com", query)).issues}
    assert titles == {"No SPF record", "No DMARC record", "No CAA record"}


async def test_a_domain_that_takes_no_mail_needs_no_mail_rules() -> None:
    assert spf_issues("x.com", Records("x.com")) == []
    assert dmarc_issues("x.com", Answer("nodata"), has_mail=False) == []


@pytest.mark.parametrize(
    ("record", "title"),
    [
        ("v=spf1 +all", "SPF allows every sender"),
        ("v=spf1 all", "SPF allows every sender"),
        ("v=spf1 mx ?all", "SPF does not say what to do with other senders"),
        (
            "v=spf1 " + " ".join(f"include:s{i}.example" for i in range(11)) + " -all",
            "SPF needs too many lookups",
        ),
    ],
)
def test_a_loose_spf_record_is_said_to_be_loose(record: str, title: str) -> None:
    records = Records("x.com", {"TXT": (f'"{record}"',)})
    assert [i.title for i in spf_issues("x.com", records)] == [title]


def test_two_spf_records_are_one_too_many() -> None:
    records = Records("x.com", {"TXT": ('"v=spf1 -all"', '"v=spf1 mx -all"')})
    assert [i.title for i in spf_issues("x.com", records)] == ["More than one SPF record"]


def test_dmarc_that_only_monitors_is_said_to() -> None:
    weak = dmarc_issues("x.com", txt("v=DMARC1; p=none; rua=mailto:a@x.com"), has_mail=True)
    assert [i.title for i in weak] == ["DMARC only monitors"]
    assert dmarc_issues("x.com", txt("v=DMARC1; p=quarantine"), has_mail=True) == []
    assert dmarc_issues("x.com", txt("v=DMARC1"), has_mail=True) == []


async def test_a_cname_to_a_missing_name_is_a_takeover() -> None:
    query = zone(
        **{
            "shop_example_com|CNAME": Answer("ok", ("old-shop.github.io.",)),
            "old-shop_github_io|A": Answer("nxdomain"),
            "blog_example_com|CNAME": Answer("ok", ("gone.internal.example.",)),
            "gone_internal_example|A": Answer("nxdomain"),
            "fine_example_com|CNAME": Answer("ok", ("cdn.example.net.",)),
            "cdn_example_net|A": Answer("ok", ("1.1.1.1",)),
        }
    )
    shop = (await analyze("shop.example.com", query)).issues
    assert [(i.title, i.severity) for i in shop if "CNAME" in i.title] == [
        ("Dangling CNAME to old-shop.github.io", Severity.HIGH)
    ]
    assert "GitHub Pages" in str(shop[0].detail) or "GitHub Pages" in str(shop[1].detail)
    blog = (await analyze("blog.example.com", query)).issues
    assert [(i.title, i.severity) for i in blog] == [
        ("Dangling CNAME to gone.internal.example", Severity.MEDIUM)
    ]
    assert not [i for i in (await analyze("fine.example.com", query)).issues if "CNAME" in i.title]


async def test_a_name_server_that_does_not_exist_is_a_takeover() -> None:
    query = zone(
        **{
            "example_com|A": Answer("ok", ("1.2.3.4",)),
            "example_com|NS": Answer("ok", ("ns1.gone-dns.example.", "ns2.example.com.")),
            "ns1_gone-dns_example|A": Answer("nxdomain"),
            "ns2_example_com|A": Answer("ok", ("2.2.2.2",)),
        }
    )
    issues = (await analyze("example.com", query)).issues
    assert [i.title for i in issues if "name server" in i.title] == [
        "Dangling name server ns1.gone-dns.example"
    ]


async def test_a_zone_transfer_is_tried_only_when_asked_and_reported_when_allowed() -> None:
    asked: list[tuple[str, str]] = []

    async def transfers(server: str, name: str) -> bool:
        asked.append((server, name))
        return server == "ns1.example.com"

    query = zone(
        **{
            "example_com|A": Answer("ok", ("1.2.3.4",)),
            "example_com|NS": Answer("ok", ("ns1.example.com.", "ns2.example.com.")),
            "ns1_example_com|A": Answer("ok", ("2.2.2.2",)),
            "ns2_example_com|A": Answer("ok", ("3.3.3.3",)),
        }
    )
    plain = await analyze("example.com", query)
    assert asked == []
    asked_for = await analyze("example.com", query, transfers)
    assert asked == [("ns1.example.com", "example.com"), ("ns2.example.com", "example.com")]
    assert [i.title for i in asked_for.issues if "transfer" in i.title] == [
        "Zone transfer is allowed"
    ]
    assert len(asked_for.issues) == len(plain.issues) + 1


async def test_a_domain_that_does_not_exist_or_does_not_answer_is_said_so() -> None:
    missing = await analyze("nope.example", lambda n, t: _answer(Answer("nxdomain")))
    assert missing.warnings == ["The name does not exist."]
    silent = await analyze("slow.example", lambda n, t: _answer(Answer("failed")))
    assert silent.warnings == ["No answer from the DNS server."]


async def test_a_record_type_that_got_no_answer_is_said_so() -> None:
    async def query(name: str, record_type: str) -> Answer:
        if record_type == "A":
            return Answer("ok", ("1.2.3.4",))
        return Answer("failed") if record_type == "MX" else Answer("nodata")

    assert "No answer for MX records." in (await analyze("example.com", query)).warnings


async def _answer(answer: Answer) -> Answer:
    return answer


def test_only_unclaimed_services_are_named() -> None:
    assert takeover_service("x.azurewebsites.net.") == "Azure App Service"
    assert takeover_service("cdn.example.net") is None


class FakeResolver:
    answers: Mapping[str, object] = {}

    def __init__(self) -> None:
        self.lifetime = 0.0

    async def resolve(self, name: str, kind: str) -> list[object]:
        outcome = self.answers[f"{name}|{kind}"]
        if isinstance(outcome, BaseException):
            raise outcome
        return list(outcome)  # type: ignore[call-overload]


class Text:
    def __init__(self, text: str) -> None:
        self.text = text

    def to_text(self) -> str:
        return self.text


async def test_the_resolver_answers_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        FakeResolver,
        "answers",
        {
            "a.example|A": [Text("1.2.3.4")],
            "b.example|A": dns.resolver.NXDOMAIN(),
            "c.example|A": dns.resolver.NoAnswer(),
            "d.example|A": dns.exception.Timeout(),
            "e.example|A": OSError("network is down"),
        },
    )
    monkeypatch.setattr(dns.asyncresolver, "Resolver", FakeResolver)
    got = [await dnscheck.ask(f"{x}.example", "A") for x in "abcde"]
    assert got == [
        Answer("ok", ("1.2.3.4",)),
        Answer("nxdomain"),
        Answer("nodata"),
        Answer("failed"),
        Answer("failed"),
    ]


async def test_a_zone_transfer_is_judged_by_whether_the_zone_could_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = {"open.example": None, "closed.example": dns.exception.FormError(), "down": OSError}

    def xfr(server: str, zone_name: str, lifetime: float):
        assert (zone_name, lifetime) == ("example.com", dnscheck.TIMEOUT_S)
        return server

    def from_xfr(xfr_result: str) -> None:
        outcome = outcomes[xfr_result]
        if outcome is not None:
            raise outcome

    monkeypatch.setattr(dnscheck.dns.query, "xfr", xfr)
    monkeypatch.setattr(dnscheck.dns.zone, "from_xfr", from_xfr)
    assert [await dnscheck.transfer_allowed(s, "example.com") for s in outcomes] == [
        True,
        False,
        False,
    ]


async def test_the_handler_reads_the_domain_and_the_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, bool]] = []

    async def fake(name: str, query: object, transfers: object = None):
        assert query is dnscheck.ask
        seen.append((name, transfers is not None))
        return "result"

    monkeypatch.setattr(dnscheck, "analyze", fake)
    assert HANDLERS["dnscheck"] is dnscheck.run
    assert await dnscheck.run({"domain": " Example.COM. "}, None) == "result"  # type: ignore[arg-type]
    assert await dnscheck.run({"domain": "a.com", "zone_transfer": True}, None) == "result"  # type: ignore[arg-type]
    assert seen == [("example.com", False), ("a.com", True)]
