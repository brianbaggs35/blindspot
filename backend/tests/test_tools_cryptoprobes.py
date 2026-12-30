"""b.oracle from scripted answers, and b.redos against real child processes."""

import base64

import pytest
from tests.analyzer_helpers import Answer, Scripted, Sent, reply

from app.tools.analyzers import HANDLERS, cryptoprobes
from app.tools.analyzers.cryptoprobes import (
    BLOCK,
    decode_ciphertext,
    encode_ciphertext,
    flip,
    time_match,
    with_param,
)
from app.tools.analyzers.fetch import FetchError
from app.tools.parsers.schema import Severity

URL = "https://app.example.com/profile?lang=en"
RAW = bytes(range(48))


# Python warns where it is to stop reading a character, which would change the bytes.
@pytest.mark.filterwarnings("error::FutureWarning")
def test_ciphertext_is_read_in_each_encoding_and_must_have_two_blocks() -> None:
    assert decode_ciphertext(encode_ciphertext(RAW, "hex")) == (RAW, "hex")
    # 0xff encodes to '/' in base64 and '_' in base64url, so the label is unambiguous here.
    full = b"\xff" * 32
    for encoding in ("base64", "base64url"):
        text = encode_ciphertext(full, encoding)
        assert decode_ciphertext(text) == (full, encoding)
    assert decode_ciphertext("zz") is None
    assert decode_ciphertext(RAW[:16].hex()) is None
    assert decode_ciphertext(RAW[:40].hex()) is None
    assert decode_ciphertext("!" * 64) is None
    assert decode_ciphertext("g" * 33) is None  # one character too many to be Base64
    assert decode_ciphertext("a=" + "b" * 30) is None  # a '=' that is not padding
    odd = base64.b64encode(b"\xfb\xff" * 24).decode()
    assert decode_ciphertext(odd) == (
        b"\xfb\xff" * 24,
        "base64url" if "-" in odd or "_" in odd else "base64",
    )


def test_flip_changes_exactly_one_byte() -> None:
    changed = flip(RAW, 3)
    assert [i for i in range(len(RAW)) if RAW[i] != changed[i]] == [3]


def test_a_parameter_is_replaced_not_added() -> None:
    assert with_param(URL, "token", "a+b") == "https://app.example.com/profile?lang=en&token=a%2Bb"
    assert with_param("https://a.example/?t=1", "t", "2") == "https://a.example/?t=2"


def oracle_site(padding_differs: bool) -> Scripted:
    def script(sent: Sent) -> Answer:
        text = (
            sent.url.rsplit("token=", 1)[-1]
            if "token=" in sent.url
            else sent.headers["Cookie"].split("=", 1)[1]
        )
        raw = decode_ciphertext(text.replace("%2B", "+").replace("%2F", "/").replace("%3D", "="))
        assert raw is not None
        data = raw[0]
        if data == RAW:
            return reply(URL, body="welcome back")
        if padding_differs and data[:BLOCK] == RAW[:BLOCK]:
            return reply(URL, 500, "padding error")
        return reply(URL, 400, "bad request")

    return Scripted(script)


async def test_different_answers_for_data_and_padding_are_an_oracle() -> None:
    client = oracle_site(padding_differs=True)
    values = {"url": URL, "parameter": "token", "value": base64.urlsafe_b64encode(RAW).decode()}
    out = await HANDLERS["oracle"](values, client)
    (issue,) = out.issues
    assert (issue.reference, issue.severity) == ("oracle:padding", Severity.HIGH)
    assert len(client.requests) == 3
    assert "decrypt" in (issue.detail or "")


async def test_one_answer_for_every_kind_of_damage_is_no_oracle_and_cookies_work() -> None:
    client = oracle_site(padding_differs=False)
    values = {"url": URL, "parameter": "token", "value": RAW.hex(), "where": "cookie"}
    out = await HANDLERS["oracle"](values, client)
    assert out.issues == []
    assert client.requests[0].headers["Cookie"] == f"token={RAW.hex()}"


async def test_an_unusable_value_or_a_refusal_is_explained() -> None:
    out = await HANDLERS["oracle"]({"url": URL, "parameter": "t", "value": "abc"}, Scripted())
    assert out.warnings == ["The value is not hex or base64 of at least two 16-byte blocks"]
    failed = await HANDLERS["oracle"](
        {"url": URL, "parameter": "t", "value": RAW.hex()}, Scripted(FetchError("Not sent"))
    )
    assert failed.warnings == ["Not sent"]


# ---- redos


async def test_a_pattern_with_nested_repeats_is_flagged_and_a_plain_one_is_not() -> None:
    out = await HANDLERS["redos"]({"pattern": r"^(a+)+$"}, Scripted())
    (issue,) = out.issues
    assert issue.reference == "redos:backtracking"
    assert "'a' repeated" in (issue.evidence or "")
    plain = await HANDLERS["redos"]({"pattern": r"^[a-z0-9]+@[a-z]+\.com$"}, Scripted())
    assert plain.issues == []


async def test_a_pattern_that_cannot_finish_in_time_is_flagged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cryptoprobes, "RUN_LIMIT_S", 0.5)
    monkeypatch.setattr(cryptoprobes, "SIZES", (40, 44, 48))
    out = await HANDLERS["redos"]({"pattern": r"^(a|aa)+$"}, Scripted())
    assert "no answer in" in (out.issues[0].evidence or "")


async def test_patterns_that_cannot_be_judged_are_explained() -> None:
    long = await HANDLERS["redos"]({"pattern": "a" * 301}, Scripted())
    assert long.warnings == ["The pattern is longer than 300 characters"]
    broken = await HANDLERS["redos"]({"pattern": "(a"}, Scripted())
    assert broken.warnings[0].startswith("The pattern is not a valid regular expression")


async def test_a_child_that_prints_nothing_gives_no_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cryptoprobes, "WORKER", "pass")
    assert await time_match("a", "a") is None
    # With no timing at all, every probe looks like a hang, so the pattern is still flagged.
    out = await HANDLERS["redos"]({"pattern": "a"}, Scripted())
    assert "no answer in" in (out.issues[0].evidence or "")
