"""b.saml, b.oidc and b.webauthn from canned documents. Nothing is sent anywhere."""

import base64
import json
from datetime import UTC, datetime

import pytest
from tests.analyzer_helpers import Scripted, reply

from app.tools.analyzers import HANDLERS
from app.tools.analyzers.federation import (
    oidc_issues,
    saml_document,
    saml_issues,
    webauthn_issues,
)
from app.tools.analyzers.fetch import Fetched, FetchError
from app.tools.parsers.base import ParseError
from app.tools.parsers.schema import Severity

NOW = datetime(2026, 1, 1, tzinfo=UTC)
PROTOCOL = 'xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"'
ASSERTION = 'xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"'
DS = 'xmlns:ds="http://www.w3.org/2000/09/xmldsig#"'


def signature(method: str = "rsa-sha256", digest: str = "xmlenc#sha256") -> str:
    return (
        f"<ds:Signature {DS}><ds:SignedInfo>"
        f'<ds:SignatureMethod Algorithm="http://www.w3.org/2001/04/xmldsig-more#{method}"/>'
        f'<ds:Reference><ds:DigestMethod Algorithm="http://www.w3.org/2001/04/{digest}"/>'
        "</ds:Reference></ds:SignedInfo></ds:Signature>"
    )


def assertion(
    expiry: str | None = "2030-01-01T00:00:00Z",
    audience: bool = True,
    signed: bool = False,
    name_id: str = "user@example.com",
) -> str:
    conditions = ""
    if expiry is not None or audience:
        attribute = f' NotOnOrAfter="{expiry}"' if expiry else ""
        restriction = (
            "<saml:AudienceRestriction><saml:Audience>sp</saml:Audience></saml:AudienceRestriction>"
            if audience
            else ""
        )
        conditions = f"<saml:Conditions{attribute}>{restriction}</saml:Conditions>"
    return (
        f"<saml:Assertion {ASSERTION}>{signature() if signed else ''}"
        f"<saml:Subject><saml:NameID>{name_id}</saml:NameID></saml:Subject>{conditions}"
        "</saml:Assertion>"
    )


def response(*assertions: str, signed: bool = False) -> bytes:
    return (
        f"<samlp:Response {PROTOCOL}>{signature() if signed else ''}{''.join(assertions)}"
        "</samlp:Response>"
    ).encode()


def rules(raw: bytes) -> set[str | None]:
    return {i.reference for i in saml_issues(raw, NOW)}


# ---- saml


def test_a_signed_assertion_with_conditions_is_clean() -> None:
    assert rules(response(assertion(signed=True))) == set()


def test_an_unsigned_response_is_critical() -> None:
    (issue,) = (
        i for i in saml_issues(response(assertion()), NOW) if i.reference == "saml:unsigned"
    )
    assert issue.severity is Severity.CRITICAL


def test_a_response_signed_without_its_assertion_can_be_wrapped() -> None:
    assert "saml:response-only-signed" in rules(response(assertion(), signed=True))


def test_two_assertions_are_flagged() -> None:
    found = rules(response(assertion(signed=True), assertion(signed=True)))
    assert "saml:many-assertions" in found


def test_weak_signature_and_digest_methods_are_flagged() -> None:
    weak = f"<saml:Assertion {ASSERTION}>{signature('rsa-sha1', 'xmldsig#sha1')}</saml:Assertion>"
    found = rules(weak.encode())
    assert {"saml:weak-signature", "saml:weak-digest"} <= found


def test_comments_in_a_name_are_flagged() -> None:
    found = rules(response(assertion(signed=True, name_id="user<!---->@evil.com")))
    assert "saml:comments" in found


def test_an_assertion_without_conditions_never_expires_and_has_no_audience() -> None:
    bare = f"<saml:Assertion {ASSERTION}>{signature()}</saml:Assertion>"
    assert "saml:no-conditions" in rules(bare.encode())


def test_missing_expiry_and_audience_are_flagged_separately() -> None:
    found = rules(response(assertion(expiry=None, signed=True)))
    assert "saml:no-expiry" in found
    found = rules(response(assertion(signed=True, audience=False)))
    assert "saml:no-audience" in found


def test_an_expired_assertion_is_noted_and_a_bad_time_is_ignored() -> None:
    assert "saml:expired" in rules(response(assertion(expiry="2020-01-01T00:00:00Z", signed=True)))
    assert "saml:expired" in rules(response(assertion(expiry="2020-01-01T00:00:00", signed=True)))
    assert "saml:expired" not in rules(response(assertion(expiry="soon", signed=True)))


def test_a_subject_confirmation_without_a_recipient_is_flagged() -> None:
    body = (
        f"<saml:Assertion {ASSERTION}>{signature()}<saml:SubjectConfirmationData/></saml:Assertion>"
    )
    assert "saml:no-recipient" in rules(body.encode())


def test_a_response_comes_as_xml_or_base64() -> None:
    raw = response(assertion())
    assert saml_document(raw.decode()) == raw
    assert saml_document(base64.b64encode(raw).decode()) == raw


@pytest.mark.parametrize("text", ["not base64 !!", "x" * 200_001])
def test_a_response_that_is_neither_is_refused(text: str) -> None:
    with pytest.raises(ParseError):
        saml_document(text)


async def test_the_saml_handler_reads_and_reports() -> None:
    handler = HANDLERS["saml"]
    out = await handler({"response": response(assertion()).decode()}, Scripted())
    assert out.tool == "b.saml"
    assert any(i.reference == "saml:unsigned" for i in out.issues)
    bad = await handler({"response": "nope nope"}, Scripted())
    assert bad.issues == []
    assert bad.warnings == ["The SAML response is neither XML nor base64"]


# ---- oidc

GOOD_DOCUMENT = {
    "issuer": "https://login.example.com",
    "authorization_endpoint": "https://login.example.com/auth",
    "token_endpoint": "https://login.example.com/token",
    "jwks_uri": "https://login.example.com/keys",
    "response_types_supported": ["code"],
    "code_challenge_methods_supported": ["S256"],
    "id_token_signing_alg_values_supported": ["RS256"],
    "token_endpoint_auth_methods_supported": ["client_secret_basic"],
}


def oidc_rules(**changes: object) -> set[str | None]:
    document = {**GOOD_DOCUMENT, **changes}
    return {i.reference for i in oidc_issues("https://login.example.com", document)}


def test_a_careful_provider_is_clean() -> None:
    assert oidc_rules() == set()


def test_unsafe_provider_settings_are_found() -> None:
    assert "oidc:issuer-not-https" in oidc_rules(issuer="http://login.example.com")
    assert "oidc:plain-endpoint" in oidc_rules(token_endpoint="http://login.example.com/token")
    assert "oidc:other-host" in oidc_rules(jwks_uri="https://cdn.other.net/keys")
    assert "oidc:implicit-flow" in oidc_rules(response_types_supported=["code", "id_token token"])
    assert "oidc:no-pkce" in oidc_rules(code_challenge_methods_supported=[])
    assert "oidc:pkce-plain" in oidc_rules(code_challenge_methods_supported=["plain"])
    assert "oidc:alg-none" in oidc_rules(id_token_signing_alg_values_supported=["none", "RS256"])
    assert "oidc:hmac-algorithms" in oidc_rules(id_token_signing_alg_values_supported=["HS256"])
    assert "oidc:public-clients" in oidc_rules(token_endpoint_auth_methods_supported=["none"])
    assert "oidc:request-uri" in oidc_rules(request_uri_parameter_supported=True)


async def test_the_oidc_handler_reads_the_discovery_document() -> None:
    client = Scripted(reply(body=json.dumps(GOOD_DOCUMENT)))
    out = await HANDLERS["oidc"]({"url": "https://login.example.com/"}, client)
    assert client.requests[0].url == "https://login.example.com/.well-known/openid-configuration"
    assert out.issues == []
    again = Scripted(reply(body=json.dumps({**GOOD_DOCUMENT, "issuer": "http://x"})))
    given = "https://login.example.com/.well-known/openid-configuration"
    out = await HANDLERS["oidc"]({"url": given}, again)
    assert again.requests[0].url == given
    assert out.issues


@pytest.mark.parametrize(
    ("answer", "warning"),
    [
        (FetchError("Refused"), "Refused"),
        (reply(body="<html>"), "The address did not return a discovery document."),
        (reply(body="[1]"), "The provider answered 200 with no discovery document."),
        (reply(status=404, body="{}"), "The provider answered 404 with no discovery document."),
    ],
)
async def test_the_oidc_handler_explains_what_it_could_not_read(
    answer: Fetched | FetchError, warning: str
) -> None:
    out = await HANDLERS["oidc"]({"url": "https://login.example.com"}, Scripted(answer))
    assert out.issues == []
    assert out.warnings == [warning]


# ---- webauthn

GOOD_OPTIONS = {
    "challenge": base64.urlsafe_b64encode(b"x" * 32).decode().rstrip("="),
    "rpId": "example.com",
    "userVerification": "required",
}


def passkey_rules(**changes: object) -> set[str | None]:
    options = {**GOOD_OPTIONS, **changes}
    return {
        i.reference for i in webauthn_issues({k: v for k, v in options.items() if v is not None})
    }


def test_good_passkey_options_are_clean_even_when_wrapped() -> None:
    assert passkey_rules() == set()
    assert webauthn_issues({"publicKey": GOOD_OPTIONS}) == []


def test_weak_passkey_options_are_found() -> None:
    assert "webauthn:no-challenge" in passkey_rules(challenge=None)
    assert "webauthn:short-challenge" in passkey_rules(challenge="AAAA")
    assert "webauthn:short-challenge" in passkey_rules(challenge="!!!!")
    assert "webauthn:short-challenge" in passkey_rules(challenge="A")
    assert "webauthn:no-rp-id" in passkey_rules(rpId=None)
    assert "webauthn:bad-rp-id" in passkey_rules(rpId="https://example.com")
    assert "webauthn:bad-rp-id" in passkey_rules(rpId=7)
    assert "webauthn:no-user-verification" in passkey_rules(userVerification="discouraged")
    assert "webauthn:no-user-verification" in passkey_rules(userVerification=None)
    assert "webauthn:direct-attestation" in passkey_rules(attestation="direct")
    assert "webauthn:credential-enumeration" in passkey_rules(allowCredentials=[{"id": "a"}])
    assert "webauthn:long-timeout" in passkey_rules(timeout=900_000)


def test_the_relying_party_and_selection_may_be_nested() -> None:
    options = {
        "challenge": GOOD_OPTIONS["challenge"],
        "rp": {"id": "example.com"},
        "authenticatorSelection": {"userVerification": "required"},
    }
    assert webauthn_issues(options) == []


async def test_the_webauthn_handler_reads_json() -> None:
    handler = HANDLERS["webauthn"]
    out = await handler({"options": json.dumps({"rpId": "example.com"})}, Scripted())
    assert "webauthn:no-challenge" in {i.reference for i in out.issues}
    for text in ("{", "[1]"):
        bad = await handler({"options": text}, Scripted())
        assert bad.issues == []
        assert bad.warnings
    big = await handler({"options": " " * 200_001}, Scripted())
    assert big.warnings == ["The options are not readable JSON: The options are too large to read"]
