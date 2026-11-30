"""b.jsstatic and b.wasm against canned scripts and modules. Nothing is executed."""

import struct

import pytest
from tests.analyzer_helpers import Scripted, reply

from app.tools.analyzers import HANDLERS
from app.tools.analyzers.fetch import FetchError
from app.tools.analyzers.staticscan import (
    call_issues,
    import_names,
    internal_address_issues,
    memory_limits,
    read_leb128,
    secret_issues,
    sections,
    source_map_issue,
    wasm_issues,
)

URL = "https://app.example.com/app.js"


def refs(issues: object) -> set[str | None]:
    return {i.reference for i in issues}  # type: ignore[attr-defined]


# ---- jsstatic


def test_a_clean_script_has_nothing_to_report() -> None:
    assert secret_issues(URL, "const x = 1;") == []
    assert call_issues(URL, "const x = 1;") == []
    assert internal_address_issues(URL, "const x = 1;") == []
    assert source_map_issue(URL, "const x = 1;") is None


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("const k = 'AKIAABCDEFGHIJKLMNOP';", "jsstatic:secret"),
        ('const key="sk_live_abcdefghijklmnopqrstuv";', "jsstatic:secret"),
        ('apiKey: "verylongsecretvalue12345"', "jsstatic:secret"),
    ],
)
def test_secrets_are_found(text: str, rule: str) -> None:
    (issue,) = secret_issues(URL, text)
    assert issue.reference == rule
    assert "AKIA" not in (issue.detail or "")


def test_dangerous_calls_are_found() -> None:
    assert refs(call_issues(URL, "eval(x)")) == {"jsstatic:eval"}
    assert refs(call_issues(URL, "new Function('a','return a')")) == {"jsstatic:new-function"}
    assert refs(call_issues(URL, "document.write(location.hash)")) == {"jsstatic:document-write"}
    assert refs(call_issues(URL, "Math.random()")) == {"jsstatic:insecure-random"}


def test_postmessage_is_judged_by_the_origin_and_target() -> None:
    assert refs(call_issues(URL, "w.postMessage(data, '*')")) == {"jsstatic:postmessage-any-origin"}
    unchecked = "addEventListener('message', function(e) { run(e.data); })"
    assert refs(call_issues(URL, unchecked)) == {"jsstatic:postmessage-no-origin-check"}
    checked = "addEventListener('message', function(e) { if (e.origin !== OK) return; })"
    assert call_issues(URL, checked) == []


def test_a_source_map_comment_is_found() -> None:
    issue = source_map_issue(URL, "//# sourceMappingURL=app.js.map\n")
    assert issue is not None
    assert issue.evidence == "app.js.map"


def test_internal_and_plain_addresses_are_found_and_capped() -> None:
    text = " ".join(f'"http://localhost:{p}/x"' for p in range(10))
    found = internal_address_issues(URL, text)
    assert len(found) == 5
    assert refs(found) == {"jsstatic:internal-address"}
    assert refs(internal_address_issues(URL, '"http://api.example.com/x"')) == {
        "jsstatic:plain-http-address"
    }
    assert internal_address_issues(URL, '"https://api.example.com/x"') == []


async def test_the_jsstatic_handler_reads_the_script_and_a_failure_is_explained() -> None:
    out = await HANDLERS["jsstatic"]({"url": URL}, Scripted(reply(URL, body="eval(x)")))
    assert refs(out.issues) == {"jsstatic:eval"}
    mapped = await HANDLERS["jsstatic"](
        {"url": URL}, Scripted(reply(URL, body="//# sourceMappingURL=app.js.map\n"))
    )
    assert refs(mapped.issues) == {"jsstatic:source-map"}
    failed = await HANDLERS["jsstatic"]({"url": URL}, Scripted(FetchError("Not sent")))
    assert failed.warnings == ["Not sent"]


# ---- wasm


def leb(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def name_bytes(name: str) -> bytes:
    return leb(len(name)) + name.encode()


def section(section_id: int, content: bytes) -> bytes:
    return bytes([section_id]) + leb(len(content)) + content


def import_section(*entries: tuple[str, str, int]) -> bytes:
    body = leb(len(entries))
    for module, name, kind in entries:
        body += name_bytes(module) + name_bytes(name) + bytes([kind])
        if kind == 0:
            body += leb(0)  # a type index
        else:
            body += bytes([1]) + leb(1) + leb(4)  # a memory with a minimum and a maximum
    return section(2, body)


def memory_section(minimum: int, maximum: int | None) -> bytes:
    body = leb(1)
    if maximum is None:
        body += bytes([0]) + leb(minimum)
    else:
        body += bytes([1]) + leb(minimum) + leb(maximum)
    return section(5, body)


def module(*parts: bytes) -> bytes:
    return b"\x00asm" + struct.pack("<I", 1) + b"".join(parts)


def test_leb128_decodes_multi_byte_numbers() -> None:
    assert read_leb128(leb(300) + b"\x00", 0) == (300, 2)
    with pytest.raises(ValueError, match="runs past"):
        read_leb128(b"\x80", 0)


def test_sections_are_split() -> None:
    data = module(section(1, b"\x00"), memory_section(1, None))
    assert [sid for sid, _ in sections(data)] == [1, 5]


def test_a_module_without_the_wasm_magic_is_refused() -> None:
    with pytest.raises(ValueError, match="magic"):
        sections(b"not wasm")


def test_a_module_with_the_wrong_version_is_refused() -> None:
    data = b"\x00asm" + struct.pack("<I", 2)
    with pytest.raises(ValueError, match="version"):
        sections(data)


def test_a_section_id_with_no_length_byte_is_refused() -> None:
    data = b"\x00asm" + struct.pack("<I", 1) + bytes([2, 0xFF])
    with pytest.raises(ValueError, match="runs past"):
        sections(data)


def test_a_section_shorter_than_its_declared_length_is_refused() -> None:
    data = b"\x00asm" + struct.pack("<I", 1) + bytes([2, 5])
    with pytest.raises(ValueError, match="section runs past"):
        sections(data)


def test_import_names_and_memory_limits_are_read() -> None:
    body = import_section(
        ("wasi_snapshot_preview1", "fd_write", 0), ("env", "memory", 2), ("env", "tick", 0)
    )
    assert import_names(body[2:]) == [
        ("wasi_snapshot_preview1", "fd_write"),
        ("env", "memory"),
        ("env", "tick"),
    ]
    assert memory_limits(memory_section(2, 10)[2:]) == (2, 10)
    assert memory_limits(memory_section(2, None)[2:]) == (2, None)


def test_a_memory_import_with_no_maximum_is_followed_by_another_entry() -> None:
    body = leb(2)
    body += name_bytes("env") + name_bytes("mem") + bytes([2, 0]) + leb(1)  # no maximum
    body += name_bytes("env") + name_bytes("tick") + bytes([0]) + leb(0)
    assert import_names(body) == [("env", "mem"), ("env", "tick")]


def test_an_import_kind_this_reader_does_not_expect_is_refused() -> None:
    body = leb(1) + name_bytes("env") + name_bytes("t") + bytes([1])
    with pytest.raises(ValueError, match="kind"):
        import_names(body)


def test_risky_imports_debug_names_and_unbounded_memory_are_flagged() -> None:
    data = module(
        import_section(("wasi_snapshot_preview1", "fd_write", 0), ("env", "harmless", 0)),
        memory_section(1, None),
        section(0, name_bytes("name")),
    )
    found = {i.reference for i in wasm_issues(URL, data)}
    assert found == {"wasm:risky-imports", "wasm:debug-names", "wasm:unbounded-memory"}
    risky = next(i for i in wasm_issues(URL, data) if i.reference == "wasm:risky-imports")
    assert risky.evidence == "fd_write"


def test_a_module_with_bounded_memory_and_no_imports_is_clean() -> None:
    data = module(memory_section(1, 4))
    assert wasm_issues(URL, data) == []


def test_imports_with_nothing_risky_report_nothing_for_them() -> None:
    data = module(import_section(("env", "harmless", 0)), memory_section(1, 4))
    assert wasm_issues(URL, data) == []


def test_sections_that_do_not_parse_are_skipped_rather_than_guessed_at() -> None:
    data = module(section(2, b""), section(5, b""))
    assert wasm_issues(URL, data) == []


async def test_the_wasm_handler_reads_the_module_and_explains_failures() -> None:
    data = module(import_section(("wasi_snapshot_preview1", "proc_exit", 0)))
    out = await HANDLERS["wasm"]({"url": URL}, Scripted(reply(URL, body=data)))
    assert {i.reference for i in out.issues} == {"wasm:risky-imports"}
    bad = await HANDLERS["wasm"]({"url": URL}, Scripted(reply(URL, body=b"not wasm")))
    assert bad.warnings
    assert "magic" in bad.warnings[0]
    failed = await HANDLERS["wasm"]({"url": URL}, Scripted(FetchError("Not sent")))
    assert failed.warnings == ["Not sent"]
