# TASK-6442: Map the headers and the body of an email to the graph

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6430
**Assigned-to**: unassigned

---

## Context

Nothing in the repository turns an email into nodes and edges, so the sender is at best an attribute of a document. This
extractor reads the headers with the standard library: no LLM, no cost, no guess. Implements spec §3 Module 9 without the
attachments (TASK-6443) and goal G7.

The input is untrusted: anyone can send an email. The blocks below were run with 14 malformed messages and 6,000 random
mutations without one exception.

---

## Scope

**Ladder**: R7 · reuses the stdlib `email` package and `strip_html_text` (`utils/jsonld_extractors.py:81`); no MIME parser exists in the repository · part of the 210 LOC of Module 9

- `EmailExtractor.extract`: email, thread and people, with their edges (tables of spec §2).
- Export it lazily from `extractors/__init__.py`.
- Tests, with a short run of random mutations.

**NOT in scope**: attachments and the constructor arguments (TASK-6443); reading a mailbox; topics; separating quoted text (spec §7 Known
Shortcuts); checking who really sent the message.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` | CREATE | `EmailExtractor` without attachments |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/__init__.py` | MODIFY | export `EmailExtractor` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py` | CREATE | mapping and malformed messages |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from parrot.knowledge.graphindex.schema import EdgeKind, NodeKind, UniversalEdge, UniversalNode   # schema.py
from parrot.utils.jsonld_extractors import strip_html_text                                        # jsonld_extractors.py:81
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/utils/jsonld_extractors.py
def strip_html_text(text: Any) -> str: ...     # :81 — unescapes, removes tags, style and script, collapses spaces
# packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py
class NodeKind(str, Enum): DOCUMENT, CONCEPT, SECTION, ...      # :36
class EdgeKind(str, Enum): REFERENCES, CONTAINS, ...            # :64
# packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/__init__.py
_LAZY_ATTRS = {"LLMGraphExtractor": "parrot.knowledge.graphindex.extractors.llm", ...}   # :36 — PEP 562
```

### Does NOT Exist
- ~~`NodeKind.EMAIL`~~, ~~`NodeKind.PERSON`~~, ~~`EdgeKind.SENT_BY`~~ — the meaning goes in `entity_type` and `roles`.
- ~~`header.addresses` for the people~~ — use `getaddresses`, which also reads broken headers.
- ~~a helper that cleans text for Postgres~~ — `_clean` is new.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#UniversalNode",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#UniversalEdge",
    "sym:packages/ai-parrot/src/parrot/utils/jsonld_extractors.py#strip_html_text"
  ]
}
```

---

## Implementation Notes

- **Reading a header parses it**, and with `policy.default` the parser can raise. `_header` is the only place that reads one.
- Postgres rejects NUL and lone surrogates (probe I). Every text that comes from the message passes through `_clean`.
- A `Message-ID` of more than 320 characters is treated as missing: ids are index keys and Postgres limits their size.
- An email always has a thread, also when it is the first one: the answers that arrive later hang from the same node.
- People and threads are undated and have a stable content, so a person in 10,000 emails keeps one version. The display name
  changes between emails: it goes on the edge and in the summary of the email, never on the person.
- The body of a person is the words of the address: Postgres indexes `steven@x.com` as one token, and the agent looks for
  "steven".
- The id of an email without `Message-ID` is the checksum of the raw message.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Create the module with the three blocks, in this order.
2. Export the class — *why*: lazily, because `bs4` should load only when an email is read.
3. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` (CREATE) — reading the message
```python
"""Map one MIME message to GraphIndex nodes and edges, with the standard library and no LLM (FEAT-1022)."""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from typing import Optional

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
```
**Why**: each helper answers with "nothing" when its header is missing or broken, so `extract` has no special cases.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` (CREATE, continued) — people and fixed nodes
```python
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


# at the end of the module, after the class:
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
```
**Why**: one entry for each address, so a sender who is also in copy gets one edge with two roles: the graph has one edge
for each pair and kind.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` (CREATE, continued) — the extractor
```python
class EmailExtractor:
    """Map one MIME message to graph nodes and edges. The input is untrusted."""

    async def extract(
        self, raw: bytes, *, origin: Optional[str] = None
    ) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """Return the nodes and edges of a message, ready for ``persist_graph``.

        A broken or missing ``Date`` leaves the email undated and a broken address is skipped; both log a warning.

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
        return nodes, edges
```
**Why**: the edges carry the date of the email; the people do not.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/__init__.py` (MODIFY)
```python
# occurrences: 1 — in __all__, AFTER `    "CodeExtractor",` insert:
    "EmailExtractor",
# occurrences: 1 — in _LAZY_ATTRS, AFTER `_LAZY_ATTRS = {` insert:
    "EmailExtractor": "parrot.knowledge.graphindex.extractors.email_message",
```
**Why**: the same mechanism that `LLMGraphExtractor` uses. Add one line to the list of the module docstring.

### FILL IN checklist
- [ ] `__all__`, `_LAZY_ATTRS` and the docstring of the package
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] Nodes, ids, attributes, roles, names, thread and dates match the two tables of spec §2
- [ ] `from parrot.knowledge.graphindex.extractors import EmailExtractor` works, and importing the package does not load `bs4`
      because of it
- [ ] None of the malformed messages below raises, and no text of a node or edge holds NUL or a lone surrogate
- [ ] An empty message raises `ValueError`
- [ ] The same message gives equal nodes and edges twice
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py — messages are built with email.message.EmailMessage or written as bytes; no real mail
async def test_mapping_of_headers(): ...              # "Steven, Jr" <Steven@X.com>, To, Cc, References, +0200, origin
async def test_sender_also_in_cc_has_both_roles(): ...
async def test_thread_root(): ...                     # References, only In-Reply-To, neither
async def test_html_only_body(): ...                  # no tags, style or script
@pytest.mark.parametrize("raw", [...])                # no date, bad date, -0000, bad address, b"From: \xff@x.com", unknown
async def test_malformed_messages(raw): ...           # charset, bad base64, no Message-ID, "<>", 5,000 characters, NUL,
                                                      # utf-7 surrogate, multipart without boundary, plain text
async def test_random_mutations_never_raise(): ...    # random.Random(7), 300 mutations; model_dump_json() on everything
async def test_empty_message_raises(): ...
```

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug graphindex-attributes-temporal-crossing --feature-id FEAT-1022`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/graphindex-attributes-temporal-crossing.json`
4. **Verify the Codebase Contract** before writing code; if something changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** the acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` inside the worktree
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6442 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6442
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 6c77e36aa164b0d33b662fb4dbfdd633481dbdb3
- Closed at (UTC): 2026-12-14T21:53:04+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 227.56s · Tokens: 118215 in / 19809 out |
