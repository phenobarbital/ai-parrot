---
title: Email graph
summary: Turn MIME messages into a GraphIndex graph and answer questions that need every matching email.
---

# Email graph

## Purpose

Use an email graph when a question needs **every** message that matches, not the few most similar ones. "All the emails
where Steven talked about Pokemon" is such a question: a vector search returns its nearest k results, and a PageIndex
tree navigates one document at a time. With the graph, each email is a node, each person it names is linked to it, and a
crossing returns every match with an exact total, in pages.

The extractor reads one MIME message with the Python standard library and no LLM. It does not read mailboxes: the
project fetches the messages (IMAP, a file export, a feed) and passes the raw bytes to the extractor.

## Public API

- [`EmailExtractor`](ref:parrot.knowledge.graphindex.extractors.email_message) — one MIME message to nodes and edges
- [`EntityQuery`, `EntityCondition`](ref:parrot.knowledge.graphindex.crossing) — the request of an entity crossing

## Configuration & Parameters

`EmailExtractor(loader_extractor=None, *, max_attachment_bytes=25 * 1024 * 1024)`

- `loader_extractor` — a `LoaderExtractor` that reads the PDF attachments through PageIndex. Without it every attachment
  becomes one node and no PDF is opened.
- `max_attachment_bytes` — an attachment over this size keeps its node and is not opened.
- `extract(raw, *, origin=None)` — `raw` is the message as bytes; `origin` (a mailbox, a folder or a feed) is stored as an
  attribute of the email. An empty `raw` raises `ValueError`.

The extractor returns `(nodes, edges)`. The email is the first node, its thread is the second.

Mapping of an email:

| Item | Node id | Kind · `entity_type` | Dated | Content |
|---|---|---|---|---|
| Email | `email:<Message-ID>` (checksum of the raw message when absent) | document · `email` | yes, `Date` header | title = subject; summary = header line with names; body = text |
| Person | `person:<address in lower case>` | concept · `person` | no | title = address; body = words of the address |
| Thread | `thread:<root Message-ID>` | concept · `thread` | no | title = root Message-ID |
| Attachment | derived from `sha256:<checksum>` only | document · `attachment` | no | title = media type and short checksum; PDF sections below it |

| Edge | Kind | Attributes |
|---|---|---|
| email → person | `references` | `roles`: any of `from`, `to`, `cc`, `bcc`; `name`: display name |
| thread → email | `contains` | — |
| email → attachment | `contains` | `file_names`: names used in that email |

Edges carry the email date. People, threads and attachments are undated with a stable content, so a person in 10,000
emails keeps one version.

Attributes of the email are `entity_type`, `message_id`, `subject`, `from`, `to`, `cc`, `bcc` (lists of addresses),
`in_reply_to`, `origin` and `attachments` (node ids). An attachment carries `entity_type`, `sha256`, `media_type` and
`size`; its file name is never a node attribute.

To answer the question, an `EntityQuery` combines an entity condition on the edges (`roles` on the edge from the email to
the person), an attribute of the email (`entity_type`) and a text condition. The example below builds it.

## Usage Examples

The example below runs as written: it maps two messages, stores them in a SQLite graph and returns the first page of the
crossing. Only the message from Steven matches, because Maria's message names Steven only in `To`.

```python
from email.message import EmailMessage
from pathlib import Path

from parrot.knowledge.graphindex.crossing import EntityCondition, EntityQuery
from parrot.knowledge.graphindex.extractors.email_message import EmailExtractor
from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.persist_sqlite import SQLitePersistence


def build_message(message_id: str, sender: str, recipient: str, subject: str, body: str) -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = message_id
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg["Date"] = "Mon, 15 Jan 2024 10:00:00 +0000"
    msg.set_content(body)
    return msg.as_bytes()


async def main(folder):
    ctx = make_stub_tenant_context("acme")
    persistence = SQLitePersistence(Path(folder))
    extractor = EmailExtractor()
    messages = [
        build_message("<m1@x.com>", "steven@x.com", "maria@x.com", "Pokemon deck", "Let us trade Pikachu."),
        build_message("<m2@x.com>", "maria@x.com", "steven@x.com", "Lunch", "Pokemon night on Friday?"),
    ]
    for raw in messages:
        nodes, edges = await extractor.extract(raw)
        await persistence.persist_graph(ctx, nodes, edges)
    query = EntityQuery(
        entities=[EntityCondition(any_of=["person:steven@x.com"], attributes={"roles": "from"})],
        attributes={"entity_type": "email"},
        text="pokemon",
    )
    return await persistence.find_by_entities(ctx, query)
```

Each page has `total`, which counts every match, and `hits`, newest first. To read the next page, pass the
`next_cursor` of the current page; the last page has none. Continue the example above with:

```python
page = await persistence.find_by_entities(ctx, query)
while page.next_cursor:
    page = await persistence.find_by_entities(ctx, query.model_copy(update={"cursor": page.next_cursor}))
```

The agent reaches the same query through `GraphIndexToolkit.find_by_entities` (see
[The Agent Toolkit](../graphindex.md#the-agent-toolkit)), on SQLite and on Postgres.

## Gotchas

- **Forged headers.** `From` and `Message-ID` can be forged. A forged `Message-ID` with a newer date replaces the email with
  that id in the same tenant; on Postgres the history keeps the previous version. Sender authentication belongs to whoever
  reads the mailbox, not to the extractor.
- **Quoted text counts as text of the reply.** An email from Steven that quotes Maria's "Pokemon" matches the question.
  The extractor does not separate quoted text from the reply.
- **Topics are not extracted here.** An email about Pikachu that never says Pokemon is reached only through a topic, from
  `LLMGraphExtractor` or from the project, or through the vector leg of a Postgres graph. The extractor itself
  produces no topics.
- **Undated emails.** A missing or broken `Date` header leaves the email undated, and it is then sorted by ingestion time.
  A broken address is skipped with a warning.
- **Names are not identities.** A display name appears only on the edge and in the summary of the email. A person is
  found by the words of the address, so a name that is not in the address needs a first search over emails. Two people
  can share a name; the address decides.
- **The same PDF read by another process reads again.** Attachments already read are remembered per extractor instance
  only. A new process opens the same PDF again, at the cost of its PageIndex summary.
- **Attached messages and inline images.** A `message/rfc822` attachment becomes an attachment node and is not opened, so
  the email inside it is not in the graph. Inline images of the HTML body are ignored.
- **Attachments are identified by checksum.** Two files with the same bytes are one node, whatever their names. One changed
  byte is another node. The name of each email is kept on its edge only.
- **Malformed input does not raise.** Only an empty message raises `ValueError`. NUL characters and lone surrogates are
  removed from every text, because Postgres rejects them.
- **Not in this extractor.** No mailbox reader (IMAP, Office 365), no Outlook `.msg` files, and no LLM. Those belong to the
  project that calls the extractor.

## Related

- [GraphIndex](../graphindex.md) — the graph, its backends and the agent toolkit
- [PageIndex](../pageindex.md) — the tree of each PDF
