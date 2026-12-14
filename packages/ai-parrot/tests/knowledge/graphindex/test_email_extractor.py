"""Unit tests for parrot.knowledge.graphindex.extractors.email_message."""

from __future__ import annotations

import hashlib
import os
import random
import subprocess
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest

from parrot.knowledge.graphindex.extractors.email_message import EmailExtractor
from parrot.knowledge.graphindex.schema import EdgeKind, NodeKind


def _walk_strings(value: Any):
    """Yield every string nested inside a dumped model structure."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _walk_strings(key)
            yield from _walk_strings(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _walk_strings(item)


def _assert_clean_postgres_text(nodes, edges) -> None:
    """Assert every serialized node/edge string is valid UTF-8 and free of NUL and lone surrogates."""
    for item in [*nodes, *edges]:
        dumped_json = item.model_dump_json()
        assert "\x00" not in dumped_json
        dumped_json.encode("utf-8")
        for text in _walk_strings(item.model_dump()):
            assert "\x00" not in text
            text.encode("utf-8")


def _build_sample_email() -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = "<msg-2@example.com>"
    msg["From"] = '"Steven, Jr" <Steven@X.com>'
    msg["To"] = "Maria <maria@x.com>, bob@x.com"
    msg["Cc"] = "Carol <CAROL@X.COM>"
    msg["Bcc"] = "hidden@x.com"
    msg["Subject"] = "Pokemon deck update"
    msg["Date"] = "Mon, 15 Jan 2024 12:30:00 +0200"
    msg["In-Reply-To"] = "<msg-1@example.com>"
    msg["References"] = "<root-0@example.com> <msg-1@example.com>"
    msg.set_content("Let us trade Pikachu tomorrow.\n")
    return msg.as_bytes()


@pytest.mark.asyncio
async def test_mapping_of_headers():
    extractor = EmailExtractor()
    raw = _build_sample_email()

    nodes, edges = await extractor.extract(raw, origin="inbox/work")

    expected_date = datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc)

    # First node is the email document.
    email = nodes[0]
    assert email.node_id == "email:msg-2@example.com"
    assert email.kind == NodeKind.DOCUMENT
    assert email.title == "Pokemon deck update"
    assert email.source_uri == "email:msg-2@example.com"
    assert email.source_date == expected_date
    assert email.body == "Let us trade Pikachu tomorrow."
    assert email.summary is not None
    assert "Steven, Jr <steven@x.com>" in email.summary
    assert "Maria <maria@x.com>" in email.summary
    assert "bob@x.com" in email.summary
    assert "Carol <carol@x.com>" in email.summary
    assert email.domain_tags == {
        "entity_type": "email",
        "message_id": "msg-2@example.com",
        "subject": "Pokemon deck update",
        "from": ["steven@x.com"],
        "to": ["maria@x.com", "bob@x.com"],
        "cc": ["carol@x.com"],
        "bcc": ["hidden@x.com"],
        "in_reply_to": "msg-1@example.com",
        "origin": "inbox/work",
    }

    # Thread node is undated with stable content.
    nodes_by_id = {node.node_id: node for node in nodes}
    thread = nodes_by_id["thread:root-0@example.com"]
    assert thread.kind == NodeKind.CONCEPT
    assert thread.title == "root-0@example.com"
    assert thread.source_uri == "thread:root-0@example.com"
    assert thread.source_date is None
    assert thread.body is None
    assert thread.domain_tags == {"entity_type": "thread"}

    # Person nodes are undated, lowercased, and store address words in body (never display name).
    steven = nodes_by_id["person:steven@x.com"]
    assert steven.kind == NodeKind.CONCEPT
    assert steven.title == "steven@x.com"
    assert steven.source_uri == "person:steven@x.com"
    assert steven.source_date is None
    assert steven.body == "steven x com"
    assert steven.domain_tags == {"entity_type": "person"}
    assert "Jr" not in (steven.title + " " + (steven.body or ""))

    # Edges carry the email date and roles/names.
    edges_by_key = {(e.source_id, e.target_id, e.kind): e for e in edges}
    thread_edge = edges_by_key[("thread:root-0@example.com", "email:msg-2@example.com", EdgeKind.CONTAINS)]
    assert thread_edge.source_date == expected_date
    assert thread_edge.domain_tags == {}

    steven_edge = edges_by_key[("email:msg-2@example.com", "person:steven@x.com", EdgeKind.REFERENCES)]
    assert steven_edge.source_date == expected_date
    assert steven_edge.domain_tags == {"roles": ["from"], "name": "Steven, Jr"}

    bob_edge = edges_by_key[("email:msg-2@example.com", "person:bob@x.com", EdgeKind.REFERENCES)]
    assert bob_edge.source_date == expected_date
    assert bob_edge.domain_tags == {"roles": ["to"]}

    carol_edge = edges_by_key[("email:msg-2@example.com", "person:carol@x.com", EdgeKind.REFERENCES)]
    assert carol_edge.domain_tags == {"roles": ["cc"], "name": "Carol"}

    hidden_edge = edges_by_key[("email:msg-2@example.com", "person:hidden@x.com", EdgeKind.REFERENCES)]
    assert hidden_edge.domain_tags == {"roles": ["bcc"]}

    # Extracting the same message twice gives equal nodes and edges.
    nodes_again, edges_again = await extractor.extract(raw, origin="inbox/work")
    assert nodes_again == nodes
    assert edges_again == edges


@pytest.mark.asyncio
async def test_sender_also_in_cc_has_both_roles():
    msg = EmailMessage()
    msg["Message-ID"] = "<self-cc@example.com>"
    msg["From"] = "Steven <steven@x.com>"
    msg["To"] = "maria@x.com"
    msg["Cc"] = "STEVEN@X.COM"
    msg["Date"] = "Tue, 16 Jan 2024 09:00:00 +0000"
    msg.set_content("Keeping myself in copy.")

    nodes, edges = await EmailExtractor().extract(msg.as_bytes())

    person_nodes = [n for n in nodes if n.domain_tags.get("entity_type") == "person"]
    assert [n.node_id for n in person_nodes] == ["person:steven@x.com", "person:maria@x.com"]

    steven_edges = [e for e in edges if e.target_id == "person:steven@x.com"]
    assert len(steven_edges) == 1
    assert steven_edges[0].kind == EdgeKind.REFERENCES
    assert steven_edges[0].domain_tags == {"roles": ["from", "cc"], "name": "Steven"}

    email = nodes[0]
    assert email.domain_tags["from"] == ["steven@x.com"]
    assert email.domain_tags["cc"] == ["steven@x.com"]


@pytest.mark.asyncio
async def test_thread_root():
    extractor = EmailExtractor()

    # 1. References wins over In-Reply-To and Message-ID.
    msg_refs = EmailMessage()
    msg_refs["Message-ID"] = "<m3@x.com>"
    msg_refs["In-Reply-To"] = "<m2@x.com>"
    msg_refs["References"] = "<m1@x.com> <m2@x.com>"
    msg_refs.set_content("body")
    nodes, edges = await extractor.extract(msg_refs.as_bytes())
    assert nodes[1].node_id == "thread:m1@x.com"
    assert edges[0].source_id == "thread:m1@x.com"

    # 2. Only In-Reply-To -> uses In-Reply-To as thread root.
    msg_reply = EmailMessage()
    msg_reply["Message-ID"] = "<m2@x.com>"
    msg_reply["In-Reply-To"] = "<m1@x.com>"
    msg_reply.set_content("body")
    nodes, edges = await extractor.extract(msg_reply.as_bytes())
    assert nodes[1].node_id == "thread:m1@x.com"
    assert edges[0].source_id == "thread:m1@x.com"

    # 3. Neither References nor In-Reply-To -> uses own Message-ID.
    msg_first = EmailMessage()
    msg_first["Message-ID"] = "<m1@x.com>"
    msg_first.set_content("body")
    nodes, edges = await extractor.extract(msg_first.as_bytes())
    assert nodes[1].node_id == "thread:m1@x.com"
    assert edges[0].source_id == "thread:m1@x.com"


@pytest.mark.asyncio
async def test_html_only_body():
    msg = EmailMessage()
    msg["Message-ID"] = "<html-only@x.com>"
    msg["Subject"] = "HTML notice"
    msg.set_content(
        "<html><head><style>body { color: red; }</style>"
        "<script>alert('boom');</script></head>"
        "<body><h1>Hello &amp; welcome</h1><p>Only <b>visible</b>&nbsp;text.</p></body></html>",
        subtype="html",
    )

    nodes, _ = await EmailExtractor().extract(msg.as_bytes())
    body = nodes[0].body
    assert body is not None
    assert "Hello & welcome" in body
    assert "Only visible text." in body
    assert "<" not in body
    assert "color: red" not in body
    assert "alert" not in body

    # Multipart/alternative prefers plain text over HTML.
    mixed = EmailMessage()
    mixed["Message-ID"] = "<mixed@x.com>"
    mixed.set_content("Plain version wins.")
    mixed.add_alternative("<p>HTML version ignored.</p>", subtype="html")
    mixed_nodes, _ = await EmailExtractor().extract(mixed.as_bytes())
    assert mixed_nodes[0].body == "Plain version wins."


_MALFORMED_MESSAGES = [
    pytest.param(
        b"Message-ID: <no-date@x.com>\r\nFrom: a@x.com\r\nSubject: No date\r\n\r\nHello",
        id="no-date",
    ),
    pytest.param(
        b"Message-ID: <bad-date@x.com>\r\nDate: not a real date\r\nFrom: a@x.com\r\n\r\nHello",
        id="bad-date",
    ),
    pytest.param(
        b"Message-ID: <minus-zero@x.com>\r\nDate: Mon, 1 Jan 2024 10:00:00 -0000\r\nFrom: a@x.com\r\n\r\nHello",
        id="minus-0000-date",
    ),
    pytest.param(
        b"Message-ID: <bad-addr@x.com>\r\n"
        b"From: not-an-address, <has space@x.com>, "
        + (b"a" * 330 + b"@x.com")
        + b"\r\n\r\nHello",
        id="bad-address",
    ),
    pytest.param(
        b"From: \xff@x.com\r\nSubject: bad byte\r\n\r\nHello",
        id="invalid-utf8-from",
    ),
    pytest.param(
        b"Message-ID: <unk-cs@x.com>\r\nContent-Type: text/plain; charset=x-unknown-999\r\n\r\nHello world",
        id="unknown-charset",
    ),
    pytest.param(
        b"Message-ID: <bad-b64@x.com>\r\n"
        b"Content-Type: text/plain\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\n"
        b"!!!not valid base64===",
        id="bad-base64",
    ),
    pytest.param(
        b"From: a@x.com\r\nSubject: No message id\r\n\r\nBody without id",
        id="no-message-id",
    ),
    pytest.param(
        b"Message-ID: <>\r\nFrom: a@x.com\r\n\r\nEmpty angle brackets",
        id="empty-angle-brackets-message-id",
    ),
    pytest.param(
        b"Message-ID: <" + (b"x" * 5_000) + b"@x.com>\r\nFrom: a@x.com\r\n\r\nHuge id",
        id="5000-char-message-id",
    ),
    pytest.param(
        b"Message-ID: <nul@x.com>\r\nFrom: a@x.com\r\nSubject: Hi\x00there\r\n\r\nBody\x00with\x00nuls",
        id="nul-bytes",
    ),
    pytest.param(
        b"Message-ID: <utf7@x.com>\r\nContent-Type: text/plain; charset=utf-7\r\n\r\nHello +2AA- world",
        id="utf7-lone-surrogate",
    ),
    pytest.param(
        b"Message-ID: <no-boundary@x.com>\r\nContent-Type: multipart/mixed\r\n\r\nOrphan payload",
        id="multipart-without-boundary",
    ),
    pytest.param(
        b"Just plain text with no headers whatsoever.",
        id="plain-text-only",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", _MALFORMED_MESSAGES)
async def test_malformed_messages(raw: bytes):
    nodes, edges = await EmailExtractor().extract(raw)
    assert len(nodes) >= 2
    assert nodes[0].kind == NodeKind.DOCUMENT
    assert nodes[1].domain_tags.get("entity_type") == "thread"
    assert len(edges) >= 1
    assert edges[0].kind == EdgeKind.CONTAINS
    _assert_clean_postgres_text(nodes, edges)

    # Check specific invariants for key malformed cases.
    if b"10:00:00 -0000" in raw:
        assert nodes[0].source_date == datetime(2024, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    if b"Message-ID: <>" in raw or (b"x" * 5_000) in raw or b"No message id" in raw:
        expected_id = f"sha256:{hashlib.sha256(raw).hexdigest()}"
        assert nodes[0].node_id == f"email:{expected_id}"
        assert nodes[1].node_id == f"thread:{expected_id}"


@pytest.mark.asyncio
async def test_random_mutations_never_raise():
    rng = random.Random(7)
    base = bytearray(_build_sample_email())
    extractor = EmailExtractor()

    for _ in range(300):
        buf = bytearray(base)
        for _ in range(rng.randint(1, 12)):
            op = rng.randrange(4)
            if op == 0 and buf:
                # Mutate a random byte (including NUL and invalid UTF-8 bytes).
                idx = rng.randrange(len(buf))
                buf[idx] = rng.choice([0x00, 0x0A, 0x0D, 0x20, 0x3A, 0x3C, 0x3E, 0x40, 0xFF, rng.randrange(256)])
            elif op == 1 and len(buf) > 4:
                # Delete a slice.
                start = rng.randrange(len(buf))
                end = min(len(buf), start + rng.randint(1, 32))
                del buf[start:end]
            elif op == 2:
                # Insert random bytes.
                idx = rng.randrange(len(buf) + 1)
                chunk = bytes(rng.randrange(256) for _ in range(rng.randint(1, 24)))
                buf[idx:idx] = chunk
            elif buf:
                # Duplicate a header/body chunk.
                start = rng.randrange(len(buf))
                end = min(len(buf), start + rng.randint(1, 24))
                idx = rng.randrange(len(buf) + 1)
                buf[idx:idx] = buf[start:end]

        mutated = bytes(buf)
        if not mutated.strip():
            with pytest.raises(ValueError):
                await extractor.extract(mutated)
            continue

        nodes, edges = await extractor.extract(mutated)
        _assert_clean_postgres_text(nodes, edges)


@pytest.mark.asyncio
async def test_empty_message_raises():
    extractor = EmailExtractor()
    for empty in (b"", b"   ", b"\r\n\t \n"):
        with pytest.raises(ValueError, match="empty message"):
            await extractor.extract(empty)


def test_lazy_export_does_not_load_bs4():
    src_dir = str(Path(__file__).resolve().parents[3] / "src")
    existing_pp = os.environ.get("PYTHONPATH", "")
    env = {
        **os.environ,
        "PYTHONPATH": f"{src_dir}:{existing_pp}" if existing_pp else src_dir,
    }
    script = (
        "import sys; "
        "import parrot.knowledge.graphindex.extractors as ex; "
        "assert 'bs4' not in sys.modules, 'bs4 was eagerly loaded'; "
        "assert 'EmailExtractor' in ex.__all__, f'missing from __all__ in {ex.__file__}'; "
        "cls = ex.EmailExtractor; "
        "assert cls.__name__ == 'EmailExtractor'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r}\nstderr={proc.stderr!r}"
