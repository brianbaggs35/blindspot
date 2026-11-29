"""The DNS providers a Let's Encrypt certificate can be proved through (the DNS-01 challenge).

Each one is a DNS API plugin of acme.sh, the ACME client in the image. The keys are never typed
into the app: they are put in the `.env` file next to `compose.yaml`, under the names the plugin
reads, and reach the container as environment variables. The app only checks which of them are set
(never showing a value), and hands the chosen provider's variables to acme.sh and to nothing else.

The names and the plugins come from acme.sh's own `dnsapi` folder (its wiki has a page for each).
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

PERSONAL_ACCESS_LABEL = "Personal access token"
KEY_LABEL = "API key"


@dataclass(frozen=True)
class Variable:
    """One environment variable of a provider."""

    name: str
    label: str
    required: bool = True


@dataclass(frozen=True)
class Provider:
    """A DNS provider, and the acme.sh plugin that talks to it."""

    id: str
    label: str
    plugin: str
    variables: tuple[Variable, ...]
    where: str  # where to make the key, in a few words


PROVIDERS: tuple[Provider, ...] = (
    Provider(
        "ionos",
        "IONOS",
        "dns_ionos",
        (
            Variable("IONOS_PREFIX", "API key prefix (the public part)"),
            Variable("IONOS_SECRET", "API key secret"),
        ),
        "IONOS Developer Console, DNS API key",
    ),
    Provider(
        "cloudflare",
        "Cloudflare",
        "dns_cf",
        (
            Variable("CF_Token", "API token with Zone:DNS:Edit"),
            Variable("CF_Account_ID", "Account id (only for tokens limited to one zone)", False),
            Variable("CF_Zone_ID", "Zone id (only for tokens limited to one zone)", False),
        ),
        "Cloudflare dashboard, My Profile, API Tokens",
    ),
    Provider(
        "route53",
        "Amazon Route 53",
        "dns_aws",
        (
            Variable("AWS_ACCESS_KEY_ID", "Access key id"),
            Variable("AWS_SECRET_ACCESS_KEY", "Secret access key"),
        ),
        "AWS IAM, a user that may change Route 53 records",
    ),
    Provider(
        "digitalocean",
        "DigitalOcean",
        "dns_dgon",
        (Variable("DO_API_KEY", PERSONAL_ACCESS_LABEL),),
        "DigitalOcean, API, Tokens",
    ),
    Provider(
        "hetzner",
        "Hetzner",
        "dns_hetznercloud",
        (Variable("HETZNER_TOKEN", "API token"),),
        "Hetzner Console, Security, API tokens",
    ),
    Provider(
        "godaddy",
        "GoDaddy",
        "dns_gd",
        (Variable("GD_Key", KEY_LABEL), Variable("GD_Secret", "API secret")),
        "GoDaddy Developer Portal, API keys",
    ),
    Provider(
        "namecheap",
        "Namecheap",
        "dns_namecheap",
        (
            Variable("NAMECHEAP_USERNAME", "Username"),
            Variable("NAMECHEAP_API_KEY", KEY_LABEL),
            Variable("NAMECHEAP_SOURCEIP", "The address you allowed in the API settings"),
        ),
        "Namecheap, Profile, Tools, API access",
    ),
    Provider(
        "ovh",
        "OVH",
        "dns_ovh",
        (
            Variable("OVH_END_POINT", "Endpoint, for example ovh-eu"),
            Variable("OVH_AK", "Application key"),
            Variable("OVH_AS", "Application secret"),
            Variable("OVH_CK", "Consumer key"),
        ),
        "OVH API, create a script application",
    ),
    Provider(
        "gandi",
        "Gandi",
        "dns_gandi_livedns",
        (Variable("GANDI_LIVEDNS_TOKEN", PERSONAL_ACCESS_LABEL),),
        "Gandi, Organizations, Personal access tokens",
    ),
    Provider(
        "porkbun",
        "Porkbun",
        "dns_porkbun",
        (
            Variable("PORKBUN_API_KEY", KEY_LABEL),
            Variable("PORKBUN_SECRET_API_KEY", "Secret API key"),
        ),
        "Porkbun, Account, API access (and switch API access on for the domain)",
    ),
    Provider(
        "desec",
        "deSEC",
        "dns_desec",
        (Variable("DEDYN_TOKEN", "API token"),),
        "deSEC, Token Management",
    ),
    Provider(
        "linode",
        "Linode (Akamai)",
        "dns_linode_v4",
        (Variable("LINODE_V4_API_KEY", PERSONAL_ACCESS_LABEL),),
        "Linode Cloud Manager, API Tokens",
    ),
    Provider(
        "vultr",
        "Vultr",
        "dns_vultr",
        (Variable("VULTR_API_KEY", KEY_LABEL),),
        "Vultr, Account, API",
    ),
)

BY_ID: Mapping[str, Provider] = {provider.id: provider for provider in PROVIDERS}

# A host name as a certificate names it: letters, digits and hyphens in labels, at least two
# labels, no wildcard. Checked by hand rather than with one regular expression.
_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


def valid_host(host: str) -> bool:
    """Whether this can be the one name a certificate is made for."""
    if len(host) > 253 or host != host.casefold():
        return False
    labels = host.split(".")
    return (
        len(labels) >= 2
        and all(_LABEL.fullmatch(label) for label in labels)
        and not (labels[-1].isdigit())
    )


def present(provider: Provider, environ: Mapping[str, str] | None = None) -> dict[str, bool]:
    """Which of the provider's variables are set to something (never their values)."""
    source = os.environ if environ is None else environ
    return {
        variable.name: bool(source.get(variable.name, "").strip())
        for variable in provider.variables
    }


def missing(provider: Provider, environ: Mapping[str, str] | None = None) -> list[str]:
    """The required variables of the provider that are not set."""
    found = present(provider, environ)
    return [
        variable.name
        for variable in provider.variables
        if variable.required and not found[variable.name]
    ]


def secrets_of(provider: Provider, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The values of the provider's variables that are set: what acme.sh is given, and what is
    scrubbed from everything it prints."""
    source = os.environ if environ is None else environ
    return {
        variable.name: source[variable.name]
        for variable in provider.variables
        if source.get(variable.name, "").strip()
    }
