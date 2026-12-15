"""FEAT-1022 spec probe: MIME parsing and the PDF -> PageIndex path, with real library code."""

import asyncio
import hashlib
import tempfile
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import fitz

from parrot.knowledge.graphindex.builder import GraphIndexBuilder
from parrot.knowledge.graphindex.extractors.loader import LoaderExtractor
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
from parrot.utils.jsonld_extractors import strip_html_text


def pdf(lines):
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for size, text in lines:
        page.insert_text((72, y), text, fontsize=size)
        y += size * 2
    return doc.tobytes()


def mail(mid, sender, name, data, html=None):
    m = EmailMessage()
    m["Message-ID"] = mid
    m["From"] = sender
    m["To"] = "Maria <maria@x.com>, STEVEN@X.com"
    m["Subject"] = "Guía de devoluciones"
    m["Date"] = "Mon, 05 Jan 2026 10:00:00 +0200"
    m["References"] = "<root@x> <mid@x>"
    if html:
        m.set_content(html, subtype="html")
    else:
        m.set_content("Hola, hablamos de Pokémon")
    m.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return m.as_bytes()


async def main():
    data = pdf(
        [
            (22, "Returns guide"),
            (11, "Return within 30 days with the receipt."),
            (18, "Exceptions"),
            (11, "Opened cards cannot be returned."),
        ]
    )
    adapter = MagicMock()
    adapter.model = "heavy"
    adapter.client.ask = AsyncMock()
    adapter.client.default_model = "m"
    adapter.ask = AsyncMock(return_value="stub summary")
    with tempfile.TemporaryDirectory() as tmp:
        tk = PageIndexToolkit(adapter=adapter, storage_dir=Path(tmp) / "trees")
        ex = LoaderExtractor(toolkit=tk)
        ids = []
        for raw in (
            mail("<a@x>", '"Steven, Jr" <Steven@X.com>', "guide.pdf", data),
            mail("<b@x>", "steven@x.com", "renamed.pdf", data, "<p>Hola <b>Pikachu</b></p>"),
        ):
            m = message_from_bytes(raw, policy=policy.default)
            body = m.get_body(preferencelist=("plain", "html"))
            text = body.get_content()
            if body.get_content_subtype() == "html":
                text = strip_html_text(text)
            print(
                "MIME  from",
                getaddresses(m.get_all("from", [])),
                "| to",
                getaddresses(m.get_all("to", [])),
                "| refs",
                str(m["references"]).split(),
                "| date",
                parsedate_to_datetime(m["date"]).isoformat(),
                "| body",
                repr(text.strip()),
            )
            att = next(m.iter_attachments())
            blob = att.get_payload(decode=True)
            sha = hashlib.sha256(blob).hexdigest()
            p = Path(tmp) / f"{sha}.pdf"
            p.write_bytes(blob)
            loader = GraphIndexBuilder._loader_for(str(p))
            print("LOADER", type(loader).__name__, "hierarchical:", ex._is_hierarchical(loader))
            docs = await loader._load(str(p))
            print("DOCS", len(docs), repr((docs[0].page_content if docs else "")[:150]))
            nodes, edges = await ex.extract(loader, str(p))
            ids.append(nodes[0].node_id)
            print(
                "NODES",
                [(n.kind.value, n.title[:30]) for n in nodes][:6],
                "| tree",
                nodes[0].domain_tags.get("pageindex_tree_id"),
                "| summary",
                repr((nodes[0].summary or "")[:60]),
            )
        print(
            "BODY",
            [
                repr(tk._content_store.load(n.content_ref.split("/")[2], n.content_ref.rsplit("/", 1)[1]) or "")[:60]
                for n in nodes
                if n.content_ref
            ],
        )
        print(
            "TREES", await tk.list_trees(), "| same id:", ids[0] == ids[1], "| adapter calls:", len(adapter.mock_calls)
        )
    broken = message_from_bytes(
        b'Subject: x\r\nDate: not a date\r\nFrom: "unterminated <a@b\r\n\r\nhi', policy=policy.default
    )
    for label, fn in (
        ("bad date", lambda: parsedate_to_datetime(broken["date"])),
        ("no date", lambda: parsedate_to_datetime(None)),
        ("bad from", lambda: getaddresses(broken.get_all("from", []))),
    ):
        try:
            print("BROKEN", label, "->", fn())
        except Exception as exc:
            print("BROKEN", label, "->", type(exc).__name__, exc)


asyncio.run(main())
