"""b.saml, b.oidc and b.webauthn: single sign-on and passkey settings, read for what is unsafe.

SAML and WebAuthn are read from what the person pastes (a SAML response, the options a server
sends for a passkey): nothing is sent, so they need no scope. OIDC reads the server's discovery
document, one ordinary GET.
"""

import base64
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Final
from urllib.parse import urlsplit

from app.tools.analyzers.common import finding, result
from app.tools.analyzers.fetch import Fetcher, FetchError
from app.tools.parsers.base import ParseError, as_list, as_object
from app.tools.parsers.schema import Issue, Severity, ToolResult
from app.tools.parsers.xmlsafe import Element, parse_xml

MAX_DOCUMENT: Final = 200_000
DS: Final = "{http://www.w3.org/2000/09/xmldsig#}"
SAMLP: Final = "{urn:oasis:names:tc:SAML:2.0:protocol}"
SAML: Final = "{urn:oasis:names:tc:SAML:2.0:assertion}"
WEAK_SIGNATURES: Final = ("rsa-sha1", "dsa-sha1", "rsa-md5", "hmac-md5")
WEAK_DIGESTS: Final = ("xmldsig#sha1", "md5")
_COMMENT = re.compile(rb"<!--")
TOOL_OIDC: Final = "b.oidc"
TOOL_WEBAUTHN: Final = "b.webauthn"


# ---- SAML


def saml_document(text: str) -> bytes:
    """The XML of a pasted SAML response: raw XML, or base64 (what a browser posts)."""
    raw = text.strip().encode()
    if len(raw) > MAX_DOCUMENT:
        raise ParseError("The SAML response is too large to read")
    if raw.startswith(b"<"):
        return raw
    try:
        return base64.b64decode(raw, validate=True)
    except ValueError:
        raise ParseError("The SAML response is neither XML nor base64") from None


def _signatures(root: Element) -> list[Element]:
    return list(root.iter(f"{DS}Signature"))


def _parent_tag(element: Element) -> str:
    parent = element.getparent()
    return "" if parent is None else str(parent.tag)


def saml_issues(raw: bytes, now: datetime) -> list[Issue]:
    """What is wrong with a SAML response or assertion."""
    root = parse_xml(raw)
    found: list[Issue] = []
    assertions = list(root.iter(f"{SAML}Assertion"))
    signatures = _signatures(root)
    signed_parents = {_parent_tag(s) for s in signatures}
    if not signatures:
        found.append(
            finding(
                "saml",
                "unsigned",
                "Nothing in the response is signed",
                Severity.CRITICAL,
                "Without a signature anyone can make an assertion for any user.",
            )
        )
    elif f"{SAML}Assertion" not in signed_parents and f"{SAMLP}Response" in signed_parents:
        found.append(
            finding(
                "saml",
                "response-only-signed",
                "Only the response is signed, not the assertion",
                Severity.MEDIUM,
                "A server that checks the response signature but reads the assertion is open "
                "to signature wrapping: test it by moving the assertion.",
            )
        )
    if len(assertions) > 1:
        found.append(
            finding(
                "saml",
                "many-assertions",
                "The response holds more than one assertion",
                Severity.MEDIUM,
                "A second assertion is how signature wrapping hides an altered one. Check that "
                "the server reads the one that was signed.",
                evidence=f"{len(assertions)} assertions",
            )
        )
    for signature in signatures:
        method = signature.find(f"{DS}SignedInfo/{DS}SignatureMethod")
        algorithm = (method.get("Algorithm") if method is not None else "") or ""
        if any(weak in algorithm.lower() for weak in WEAK_SIGNATURES):
            found.append(
                finding(
                    "saml",
                    "weak-signature",
                    "The signature uses SHA-1 or MD5",
                    Severity.LOW,
                    "Use RSA-SHA256 or better.",
                    evidence=algorithm,
                )
            )
        found += [
            finding(
                "saml",
                "weak-digest",
                "The digest is SHA-1 or MD5",
                Severity.LOW,
                "Use SHA-256 or better.",
                evidence=digest.get("Algorithm"),
            )
            for digest in signature.iter(f"{DS}DigestMethod")
            if any(weak in (digest.get("Algorithm") or "").lower() for weak in WEAK_DIGESTS)
        ]
    if _COMMENT.search(raw):
        found.append(
            finding(
                "saml",
                "comments",
                "The response contains XML comments",
                Severity.INFO,
                "A comment inside NameID can split a user name in a parser that drops it "
                "(CVE-2017-11427 class). Test `user<!---->@evil.com`.",
            )
        )
    found += _saml_conditions(root, assertions, now)
    return found


def _saml_conditions(root: Element, assertions: list[Element], now: datetime) -> list[Issue]:
    found: list[Issue] = []
    for assertion in assertions:
        conditions = assertion.find(f"{SAML}Conditions")
        if conditions is None:
            found.append(
                finding(
                    "saml",
                    "no-conditions",
                    "The assertion has no Conditions",
                    Severity.MEDIUM,
                    "Without NotOnOrAfter and an audience the assertion never expires and "
                    "works for any service.",
                )
            )
            continue
        if conditions.get("NotOnOrAfter") is None:
            found.append(
                finding(
                    "saml",
                    "no-expiry",
                    "The assertion never expires",
                    Severity.MEDIUM,
                    "NotOnOrAfter is missing, so a captured assertion can be replayed.",
                )
            )
        elif _past(conditions.get("NotOnOrAfter") or "", now):
            found.append(
                finding(
                    "saml",
                    "expired",
                    "The assertion has expired",
                    Severity.INFO,
                    "A server that still accepts it does not check the time.",
                    evidence=conditions.get("NotOnOrAfter"),
                )
            )
        if assertion.find(f"{SAML}Conditions/{SAML}AudienceRestriction") is None:
            found.append(
                finding(
                    "saml",
                    "no-audience",
                    "The assertion names no audience",
                    Severity.MEDIUM,
                    "Without an audience, an assertion made for one service works on another.",
                )
            )
    confirmation = root.find(f".//{SAML}SubjectConfirmationData")
    if confirmation is not None and confirmation.get("Recipient") is None:
        found.append(
            finding(
                "saml",
                "no-recipient",
                "The subject confirmation has no Recipient",
                Severity.LOW,
                "The Recipient ties an assertion to the endpoint it was sent to.",
            )
        )
    return found


def _past(stamp: str, now: datetime) -> bool:
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)) < now


def saml(values: Mapping[str, object]) -> ToolResult:
    """The handler: `response` holds a SAML response, as XML or base64. It reads nothing from
    the target, so, like `jwt`, it has no use for a fetcher (`app/tools/analyzers/__init__.py`
    wraps it to run off the event loop)."""
    try:
        issues = saml_issues(saml_document(str(values["response"])), datetime.now(UTC))
    except ParseError as error:
        return result("b.saml", [], warnings=[str(error)])
    return result("b.saml", issues)


# ---- OIDC


def _append(issues: list[Issue], issue: Issue | None) -> None:
    if issue is not None:
        issues.append(issue)


def _issuer_issue(issuer: str, url: str) -> Issue | None:
    if issuer and not issuer.startswith("https://"):
        return finding(
            "oidc",
            "issuer-not-https",
            "The issuer is not an HTTPS address",
            Severity.HIGH,
            "Tokens and keys are fetched over a connection anyone can change.",
            target=url,
            evidence=issuer,
        )
    return None


def _endpoint_issues(document: Mapping[str, object], host: str, url: str) -> list[Issue]:
    found: list[Issue] = []
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri", "userinfo_endpoint"):
        endpoint = str(document.get(name, ""))
        if endpoint.startswith("http://"):
            found.append(
                finding(
                    "oidc",
                    "plain-endpoint",
                    f"{name} is not HTTPS",
                    Severity.HIGH,
                    "A code, token or key sent over HTTP can be read and changed.",
                    target=url,
                    evidence=endpoint,
                )
            )
        elif endpoint and host and urlsplit(endpoint).netloc != host:
            found.append(
                finding(
                    "oidc",
                    "other-host",
                    f"{name} is on another host than the issuer",
                    Severity.INFO,
                    "Check that the host is meant to speak for the issuer.",
                    target=url,
                    evidence=endpoint,
                )
            )
    return found


def _implicit_flow_issue(response_types: list[str], url: str) -> Issue | None:
    implicit = [t for t in response_types if "token" in t.split()]
    if not implicit:
        return None
    return finding(
        "oidc",
        "implicit-flow",
        "The implicit flow is offered",
        Severity.MEDIUM,
        "Tokens in the address fragment leak through history and referrers. Use the "
        "authorization code flow with PKCE.",
        target=url,
        evidence=", ".join(implicit),
    )


def _pkce_issue(methods: list[str], url: str) -> Issue | None:
    if not methods:
        return finding(
            "oidc",
            "no-pkce",
            "PKCE is not advertised",
            Severity.MEDIUM,
            "Without PKCE an intercepted authorization code can be redeemed by an attacker.",
            target=url,
        )
    if "S256" not in methods:
        return finding(
            "oidc",
            "pkce-plain",
            "PKCE offers only `plain`",
            Severity.LOW,
            "`plain` gives no protection if the request is seen.",
            target=url,
        )
    return None


def _algorithm_issues(algorithms: list[str], url: str) -> list[Issue]:
    found: list[Issue] = []
    if "none" in algorithms:
        found.append(
            finding(
                "oidc",
                "alg-none",
                "ID tokens may be unsigned (`none`)",
                Severity.HIGH,
                "A client that trusts what the provider says it supports may accept an "
                "unsigned token.",
                target=url,
            )
        )
    weak = [a for a in algorithms if a.startswith("HS")]
    if weak:
        found.append(
            finding(
                "oidc",
                "hmac-algorithms",
                "ID tokens may be signed with a shared secret",
                Severity.LOW,
                "HS256 and friends need the client secret to be strong and kept "
                "private; confusion with public-key algorithms is a classic bug.",
                target=url,
                evidence=", ".join(weak),
            )
        )
    return found


def _public_clients_issue(methods: list[str], url: str) -> Issue | None:
    if "none" not in methods:
        return None
    return finding(
        "oidc",
        "public-clients",
        "The token endpoint takes clients with no secret",
        Severity.INFO,
        "Fine for apps in a browser or phone; check that confidential clients cannot use it.",
        target=url,
    )


def _request_uri_issue(document: Mapping[str, object], url: str) -> Issue | None:
    if document.get("request_uri_parameter_supported") is not True:
        return None
    return finding(
        "oidc",
        "request-uri",
        "request_uri is supported",
        Severity.LOW,
        "A request object fetched from an address the client names is a server-side "
        "request forgery channel. Test it.",
        target=url,
    )


def oidc_issues(url: str, document: Mapping[str, object]) -> list[Issue]:
    """What the discovery document of an OpenID provider gives away."""

    def values(name: str) -> list[str]:
        return [str(v) for v in as_list(document.get(name)) or []]

    issuer = str(document.get("issuer", ""))
    found: list[Issue] = [*_endpoint_issues(document, urlsplit(issuer).netloc, url)]
    _append(found, _issuer_issue(issuer, url))
    _append(found, _implicit_flow_issue(values("response_types_supported"), url))
    _append(found, _pkce_issue(values("code_challenge_methods_supported"), url))
    found += _algorithm_issues(values("id_token_signing_alg_values_supported"), url)
    _append(found, _public_clients_issue(values("token_endpoint_auth_methods_supported"), url))
    _append(found, _request_uri_issue(document, url))
    return found


async def oidc(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is the provider's address (or its discovery document)."""
    base = str(values["url"]).rstrip("/")
    address = (
        base
        if base.endswith("openid-configuration")
        else f"{base}/.well-known/openid-configuration"
    )
    try:
        page = await fetcher.get(address)
        document = as_object(json.loads(page.text()))
    except FetchError as error:
        return result(TOOL_OIDC, [], warnings=[str(error)])
    except ValueError, RecursionError:
        return result(TOOL_OIDC, [], warnings=["The address did not return a discovery document."])
    if page.status != 200 or document is None:
        return result(
            TOOL_OIDC,
            [],
            warnings=[f"The provider answered {page.status} with no discovery document."],
        )
    return result(TOOL_OIDC, oidc_issues(address, document))


# ---- WebAuthn

MIN_CHALLENGE_BYTES: Final = 16


def _decode_b64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _challenge_issue(inner: Mapping[str, object]) -> Issue | None:
    challenge = inner.get("challenge")
    if not isinstance(challenge, str):
        return finding(
            "webauthn",
            "no-challenge",
            "There is no challenge",
            Severity.CRITICAL,
            "A passkey ceremony without a challenge can be replayed.",
        )
    try:
        size = len(_decode_b64(challenge))
    except ValueError:
        size = 0
    if size >= MIN_CHALLENGE_BYTES:
        return None
    return finding(
        "webauthn",
        "short-challenge",
        "The challenge is short or not base64url",
        Severity.MEDIUM,
        f"Use at least {MIN_CHALLENGE_BYTES} random bytes.",
        evidence=f"{size} bytes",
    )


def _rp_id_issue(inner: Mapping[str, object]) -> Issue | None:
    rp_id = inner.get("rpId") or (as_object(inner.get("rp")) or {}).get("id")
    if rp_id is None:
        return finding(
            "webauthn",
            "no-rp-id",
            "No relying party id is set",
            Severity.LOW,
            "The browser then uses the page's host; set it so a subdomain or a look-alike "
            "cannot take over the passkey.",
        )
    if not isinstance(rp_id, str) or "/" in rp_id or ":" in rp_id:
        return finding(
            "webauthn",
            "bad-rp-id",
            "The relying party id is not a domain",
            Severity.MEDIUM,
            "It must be a registrable domain without a scheme or port.",
            evidence=str(rp_id),
        )
    return None


def _user_verification_issue(inner: Mapping[str, object]) -> Issue | None:
    selection = as_object(inner.get("authenticatorSelection")) or {}
    verification = selection.get("userVerification") or inner.get("userVerification")
    if verification not in (None, "discouraged"):
        return None
    return finding(
        "webauthn",
        "no-user-verification",
        "User verification is not required",
        Severity.MEDIUM,
        "A stolen phone or key can sign in without a PIN or biometric. Use `required`.",
        evidence=str(verification),
    )


def _attestation_issue(inner: Mapping[str, object]) -> Issue | None:
    if inner.get("attestation") != "direct":
        return None
    return finding(
        "webauthn",
        "direct-attestation",
        "Direct attestation is requested",
        Severity.INFO,
        "It identifies the device model of every user. Ask for it only when a policy needs it.",
    )


def _credential_enumeration_issue(inner: Mapping[str, object]) -> Issue | None:
    if not as_list(inner.get("allowCredentials")):
        return None
    return finding(
        "webauthn",
        "credential-enumeration",
        "The server lists the user's credentials",
        Severity.LOW,
        "Asking for a name and getting credentials back tells an "
        "attacker whether the account exists. Use discoverable credentials.",
    )


def _timeout_issue(inner: Mapping[str, object]) -> Issue | None:
    timeout = inner.get("timeout")
    if not (isinstance(timeout, int) and timeout > 600_000):
        return None
    return finding(
        "webauthn",
        "long-timeout",
        "The ceremony may stay open for over ten minutes",
        Severity.INFO,
        "A long timeout widens the window for a replayed challenge.",
        evidence=f"{timeout} ms",
    )


def webauthn_issues(options: Mapping[str, object]) -> list[Issue]:
    """What is weak in the options a server sends to create or use a passkey. They may be the
    options themselves or wrapped in `publicKey`."""
    inner = as_object(options.get("publicKey", options)) or {}
    found: list[Issue] = []
    _append(found, _challenge_issue(inner))
    _append(found, _rp_id_issue(inner))
    _append(found, _user_verification_issue(inner))
    _append(found, _attestation_issue(inner))
    _append(found, _credential_enumeration_issue(inner))
    _append(found, _timeout_issue(inner))
    return found


def webauthn(values: Mapping[str, object]) -> ToolResult:
    """The handler: `options` holds the JSON the server sends for a passkey ceremony. It reads
    nothing from the target, so, like `jwt`, it has no use for a fetcher
    (`app/tools/analyzers/__init__.py` wraps it to run off the event loop)."""
    try:
        text = str(values["options"])
        if len(text) > MAX_DOCUMENT:
            raise ParseError("The options are too large to read")
        options = as_object(json.loads(text))
    except (ValueError, RecursionError) as error:
        return result(TOOL_WEBAUTHN, [], warnings=[f"The options are not readable JSON: {error}"])
    if options is None:
        return result(TOOL_WEBAUTHN, [], warnings=["The options are not a JSON object."])
    return result(TOOL_WEBAUTHN, webauthn_issues(options))
