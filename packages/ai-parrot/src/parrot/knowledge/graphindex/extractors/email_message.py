"""Map one MIME message to GraphIndex nodes and edges, with the standard library and no LLM (FEAT-1022)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import tempfile
from collections.abc import Iterator
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Optional

from parrot.knowledge.graphindex.extractors.loader import LoaderExtractor, _make_node_id
from parrot.knowledge.graphindex.schema import EdgeKind, NodeKind, UniversalEdge, UniversalNode
from parrot.utils.jsonld_extractors import strip_html_text

logger = logging.getLogger(__name__)

_ROLES = ("from", "to", "cc", "bcc")
_SUMMARY_CHARS = 2_000
#: Ids are index keys in Postgres (limit: about 2,700 bytes). A longer identifier is forged or broken.
_ID_CHARS = 320


def _clean(text: str) -> str:
    """Remove what Postgres rejects: NUL characters and lone surrogates."""
    return text.encode("utf-8", "ignore").decode("utf-8").replace("\x00", "")


def _header(msg: EmailMessage, name: str) -> list[str]:
    """Values of a header. Reading one parses it, and the parser can raise on hostile input."""
    try:
        return [_clean(str(value)) for value in msg.get_all(name, [])]
    except Exception as exc:  # noqa: BLE001 — the message is untrusted
        logger.warning("Unreadable %s header skipped: %s", name, exc)
        return []


def _ids(msg: EmailMessage, name: str) -> list[str]:
    """Usable message ids of a header, without angle brackets."""
    words = (word.strip("<>,") for value in _header(msg, name) for word in value.split())
    return [word for word in words if word and len(word) <= _ID_CHARS]


def _date(msg: EmailMessage) -> Optional[datetime]:
    """The ``Date`` header in UTC, or ``None`` when it is missing or broken."""
    values = _header(msg, "date")
    try:
        when = parsedate_to_datetime(values[0])
        return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (IndexError, TypeError, ValueError, OverflowError):
        logger.warning("Email without a usable date: %r", values[:1])
        return None


def _body(msg: EmailMessage) -> Optional[str]:
    """Plain text of the message; HTML only when there is no plain part."""
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return None
    try:
        text = part.get_content()
    except (LookupError, UnicodeError, ValueError):  # unknown charset or broken encoding
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_subtype() == "html":
        text = strip_html_text(text)
    return _clean(text).strip() or None


def _people(msg: EmailMessage) -> dict[str, dict]:
    """``{address: {"roles": [...], "name": str}}`` in the order of the headers."""
    people: dict[str, dict] = {}
    for role in _ROLES:
        for name, address in getaddresses(_header(msg, role)):
            address = address.strip().lower()
            if "@" not in address or len(address) > _ID_CHARS or re.search(r"\s", address):
                logger.warning("Unusable address skipped in %s: %r", role, address[:80])
                continue
            person = people.setdefault(address, {"roles": [], "name": ""})
            if role not in person["roles"]:
                person["roles"].append(role)
            person["name"] = person["name"] or name.strip()
    return people


def _summary(people: dict[str, dict]) -> Optional[str]:
    """Header line with the display names: the only text of the email where a name can be found."""
    parts = []
    for role in _ROLES:
        who = [f"{p['name']} <{a}>" if p["name"] else a for a, p in people.items() if role in p["roles"]]
        if who:
            parts.append(f"{role.capitalize()}: {', '.join(who)}")
    return " · ".join(parts)[:_SUMMARY_CHARS] or None


def _attachment_parts(msg: EmailMessage) -> Iterator[tuple[bytes, str, str]]:
    """``(content, media type, file name)`` of every attached file, at any depth.

    ``iter_attachments`` misses files inside ``multipart/alternative``, where some clients put them. Attached messages
    are files: they are not opened. Images that belong to the HTML are ignored.
    """
    pending = [msg]
    while pending:
        part = pending.pop(0)
        try:
            if part.get_content_type() == "message/rfc822":
                yield part.get_payload(0).as_bytes(policy=policy.compat32), "message/rfc822", _file_name(part)
            elif part.is_multipart():
                pending[:0] = part.get_payload()
            elif part.is_attachment() or (
                part.get_content_maintype() not in ("image", "multipart")
                and (part.get_filename() or part.get_content_maintype() != "text")
            ):
                media_type = _clean(part.get_content_type())[:100]
                yield part.get_payload(decode=True) or b"", media_type, _file_name(part)
        except Exception as exc:  # noqa: BLE001 — the message is untrusted
            logger.warning("Unreadable attachment skipped: %s", exc)


def _file_name(part: EmailMessage) -> str:
    """Name given by the sender. It is data for an edge, never a path."""
    return _clean(part.get_filename() or "").strip()[:255]


class EmailExtractor:
    """Map one MIME message to graph nodes and edges. The input is untrusted.

    Args:
        loader_extractor: Reads the PDFs. Without it every attachment becomes a single node and no PDF is opened.
        max_attachment_bytes: A larger PDF keeps its node and is not opened.
    """

    def __init__(
        self, loader_extractor: Optional[LoaderExtractor] = None, *, max_attachment_bytes: int = 25 * 1024 * 1024
    ) -> None:
        self._loader_extractor = loader_extractor
        self._max_attachment_bytes = max_attachment_bytes
        self._lock = asyncio.Lock()
        # shortcut: PDFs already read are remembered per instance; persist the list when repeated reads cost too much
        self._read: dict[str, tuple[list[UniversalNode], list[UniversalEdge]]] = {}

    async def extract(
        self, raw: bytes, *, origin: Optional[str] = None
    ) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """Return the nodes and edges of a message, ready for ``persist_graph``.

        Maps headers, body, thread, people and attachments. A broken or missing ``Date`` leaves the email undated; a
        broken address is skipped; a failing PDF keeps its attachment node. Each case logs a warning.

        Args:
            raw: The message as bytes.
            origin: Mailbox, folder or feed it came from; stored as an attribute of the email.

        Returns:
            Tuple of ``(nodes, edges)``; the email is the first node.

        Raises:
            ValueError: When ``raw`` is empty.
        """
        if not raw.strip():
            raise ValueError("EmailExtractor: empty message")
        msg = message_from_bytes(raw, policy=policy.default)
        when, people = _date(msg), _people(msg)
        message_id = next(iter(_ids(msg, "message-id")), "") or f"sha256:{hashlib.sha256(raw).hexdigest()}"
        reply_to = next(iter(_ids(msg, "in-reply-to")), "")
        root = next(iter(_ids(msg, "references")), "") or reply_to or message_id
        email_id, thread_id = f"email:{message_id}", f"thread:{root}"
        subject = " ".join(_header(msg, "subject")).strip()
        tags: dict = {"entity_type": "email", "message_id": message_id, "subject": subject}
        tags.update({role: [a for a, p in people.items() if role in p["roles"]] for role in _ROLES})
        tags.update({"in_reply_to": reply_to, "origin": _clean(origin or "")})
        email = UniversalNode(
            node_id=email_id,
            kind=NodeKind.DOCUMENT,
            title=subject or "(no subject)",
            source_uri=email_id,
            summary=_summary(people),
            body=_body(msg),
            source_date=when,
            domain_tags={key: value for key, value in tags.items() if value},
        )
        nodes = [email, _concept(thread_id, root, "thread")]
        edges = [UniversalEdge(source_id=thread_id, target_id=email_id, kind=EdgeKind.CONTAINS, source_date=when)]
        for address, person in people.items():
            person_id = f"person:{address}"
            nodes.append(_concept(person_id, address, "person", body=" ".join(re.findall(r"\w+", address))))
            edges.append(
                UniversalEdge(
                    source_id=email_id,
                    target_id=person_id,
                    kind=EdgeKind.REFERENCES,
                    source_date=when,
                    domain_tags={key: value for key, value in person.items() if value},
                )
            )
        file_nodes, file_edges = await self._attach(msg, email)
        return nodes + file_nodes, edges + file_edges

    async def _attach(self, msg: EmailMessage, email: UniversalNode) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """Nodes of the attached files and their edges from the email, one per checksum."""
        nodes: list[UniversalNode] = []
        edges: list[UniversalEdge] = []
        names: dict[str, list[str]] = {}
        for data, media_type, name in _attachment_parts(msg):
            uri = f"sha256:{hashlib.sha256(data).hexdigest()}"
            node_id = _make_node_id(uri, "__root__")
            if node_id not in names:
                names[node_id] = []
                async with self._lock:  # two emails with the same PDF: one tree, read once
                    file_nodes, file_edges = await self._file(data, media_type, uri, node_id)
                nodes += file_nodes
                edges += file_edges
            if name and name not in names[node_id]:
                names[node_id].append(name)
        for node_id, file_names in names.items():
            edges.append(
                UniversalEdge(
                    source_id=email.node_id,
                    target_id=node_id,
                    kind=EdgeKind.CONTAINS,
                    source_date=email.source_date,
                    domain_tags={"file_names": file_names} if file_names else {},
                )
            )
        if names:
            email.domain_tags["attachments"] = list(names)
        return nodes, edges

    async def _file(
        self, data: bytes, media_type: str, uri: str, node_id: str
    ) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """The attachment node and, for a PDF, its sections. The type of a PDF comes from its content."""
        is_pdf = data.startswith(b"%PDF-")
        media_type = "application/pdf" if is_pdf else media_type
        node = UniversalNode(
            node_id=node_id,
            kind=NodeKind.DOCUMENT,
            title=f"{media_type} {uri[7:19]}",
            source_uri=uri,
            domain_tags={"entity_type": "attachment", "sha256": uri[7:], "media_type": media_type, "size": len(data)},
        )
        if not is_pdf or self._loader_extractor is None:
            return [node], []
        if len(data) > self._max_attachment_bytes:
            logger.warning("Attachment %s not opened: %d bytes", uri[:19], len(data))
            return [node], []
        if node_id not in self._read:
            nodes, edges = await self._read_pdf(data, uri)
            if not nodes:
                return [node], []
            self._read[node_id] = nodes, edges
        nodes, edges = self._read[node_id]
        node.summary = nodes[0].summary
        node.domain_tags.update(nodes[0].domain_tags)
        return [node, *(n.model_copy(deep=True) for n in nodes[1:])], [e.model_copy(deep=True) for e in edges]

    async def _read_pdf(self, data: bytes, uri: str) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """Run the PDF through the loader extractor; empty when it cannot be read."""
        from parrot.knowledge.graphindex.builder import GraphIndexBuilder  # the builder imports this package

        try:
            with tempfile.TemporaryDirectory(prefix="graphindex-") as folder:
                path = Path(folder) / f"{uri[7:]}.pdf"
                await asyncio.to_thread(path.write_bytes, data)
                loader = GraphIndexBuilder._loader_for(str(path))
                if loader is None:
                    return [], []
                return await self._loader_extractor.extract(loader, str(path), source_uri=uri)
        except Exception as exc:  # noqa: BLE001 — the file is untrusted; its node stays
            logger.warning("Attachment %s could not be read: %s", uri[:19], exc)
            return [], []


def _concept(node_id: str, title: str, entity_type: str, body: Optional[str] = None) -> UniversalNode:
    """Undated node with a stable content: the same person or thread never gets a second version."""
    return UniversalNode(
        node_id=node_id,
        kind=NodeKind.CONCEPT,
        title=title,
        source_uri=node_id,
        body=body,
        domain_tags={"entity_type": entity_type},
    )
