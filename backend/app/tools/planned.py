"""The tools a methodology names that Blindspot cannot run yet: what each one is, in words a person
can read, and why it is not available.

A test's playbook lists tools by id, and an id such as `p.osint` says nothing. Every id that has no
manifest is described here, so a page never shows a bare id and never says "not available" without
a reason. When a tool gets its manifest, its entry here is removed (a test keeps the two apart).
"""

from dataclasses import dataclass
from typing import Final

# The reasons, said the same way wherever they are shown.
NOT_DRIVEN: Final = (
    "The program is in Blindspot's image, but Blindspot does not have a definition that lets an "
    "agent run it yet."
)
NOT_WRITTEN: Final = "This part of Blindspot has not been written yet."
NOT_SHIPPED: Final = (
    "The program is not in Blindspot's image. An administrator can add it as a custom tool."
)
NOT_RUN_BY_US: Final = (
    "It is a separate service that you would run yourself, and Blindspot cannot use one yet."
)


@dataclass(frozen=True)
class PlannedTool:
    id: str
    name: str
    explain: str
    reason: str


def _planned(tool_id: str, name: str, explain: str, reason: str) -> tuple[str, PlannedTool]:
    return tool_id, PlannedTool(tool_id, name, explain, reason)


PLANNED: Final[dict[str, PlannedTool]] = dict(
    (
        _planned(
            "b.openapi",
            "API description importer",
            "Reads an OpenAPI (Swagger) file and lists the endpoints and values it describes.",
            NOT_WRITTEN,
        ),
        _planned(
            "b.osint",
            "Public records search",
            "Looks the target up in public sources, such as certificate logs and web archives, "
            "without sending it any traffic.",
            NOT_WRITTEN,
        ),
        _planned(
            "b.redirect",
            "Open redirect tester",
            "Checks whether the application can be made to send a visitor to another site.",
            NOT_WRITTEN,
        ),
        _planned(
            "c.amass",
            "OWASP Amass",
            "Maps the host names and addresses that belong to an organisation.",
            NOT_SHIPPED,
        ),
        _planned(
            "c.gobuster",
            "Gobuster",
            "Guesses hidden folders, files and host names from word lists.",
            NOT_SHIPPED,
        ),
        _planned(
            "c.grpcurl",
            "grpcurl",
            "Talks to gRPC services from the command line, and lists what they offer.",
            NOT_SHIPPED,
        ),
        _planned(
            "c.hydra",
            "THC Hydra",
            "Tries many passwords against a sign-in, to see whether it locks out or slows down.",
            NOT_SHIPPED,
        ),
        _planned(
            "c.wasmtools",
            "WebAssembly tools",
            "Takes WebAssembly modules apart to read what they import, export and do.",
            NOT_SHIPPED,
        ),
        _planned(
            "o.searxng",
            "SearXNG search",
            "A search engine you host yourself, for searching what is public about the target.",
            NOT_RUN_BY_US,
        ),
        _planned(
            "p.403",
            "nomore403",
            "Tries variations of a request to get past a refused (403) page.",
            NOT_SHIPPED,
        ),
        _planned(
            "p.commix",
            "commix",
            "Finds and confirms command injection.",
            NOT_DRIVEN,
        ),
        _planned(
            "p.dalfox",
            "Dalfox",
            "Finds and confirms cross-site scripting (XSS).",
            NOT_DRIVEN,
        ),
        _planned(
            "p.graphql",
            "graphw00f",
            "Works out which GraphQL server an application uses.",
            NOT_DRIVEN,
        ),
        _planned(
            "p.osint",
            "theHarvester",
            "Collects the email addresses, host names and people that public sources tie to a "
            "domain.",
            NOT_DRIVEN,
        ),
        _planned(
            "p.retire",
            "Retire.js",
            "Finds JavaScript libraries with known vulnerabilities.",
            NOT_DRIVEN,
        ),
        _planned(
            "p.schemathesis",
            "Schemathesis",
            "Sends generated requests to an API from its description, to make it misbehave.",
            NOT_DRIVEN,
        ),
        _planned(
            "p.sstimap",
            "SSTImap",
            "Finds and confirms server-side template injection.",
            NOT_DRIVEN,
        ),
        _planned(
            "p.ysoserial",
            "ysoserial",
            "Makes test payloads that show whether an application unpacks untrusted Java objects.",
            NOT_DRIVEN,
        ),
    )
)


def label(tool_id: str) -> str:
    """A planned tool's name with its id, such as `theHarvester (p.osint)`; any other id as it
    is."""
    planned = PLANNED.get(tool_id)
    return f"{planned.name} ({tool_id})" if planned else tool_id
