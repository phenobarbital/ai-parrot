"""Tests for glossary gap candidate extraction and persistence."""

import time
import unicodedata
from datetime import datetime, timedelta, timezone

import pytest

from parrot.knowledge.wiki.glossary.gaps import GAP_RETENTION_DAYS, MAX_GAPS_PER_TEXT, jargon_candidates
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService


def test_jargon_candidates_shapes_and_consumed_spans() -> None:
    """Candidate extraction recognises jargon shapes but skips matched text."""
    text = 'ask TROC about SalesBoard q4_close and "la sábana grande" today'
    assert jargon_candidates(text, []) == ["TROC", "SalesBoard", "q4_close", "la sábana grande"]
    start = text.index("TROC")
    assert "TROC" not in jargon_candidates(text, [(start, start + 4)])
    assert jargon_candidates("T-ROC KPI2 iPlan ordinary words", []) == ["T-ROC", "KPI2", "iPlan"]
    assert jargon_candidates("“curly phrase” and 'single phrase'", []) == ["curly phrase", "single phrase"]


def test_jargon_candidates_are_deduplicated_and_capped() -> None:
    """Repeated candidates are de-duplicated and the result remains bounded."""
    text = " ".join(["TROC", *[f"KPI{index}" for index in range(MAX_GAPS_PER_TEXT + 2)], "TROC"])
    candidates = jargon_candidates(text, [])
    assert candidates[0] == "TROC"
    assert len(candidates) == MAX_GAPS_PER_TEXT


@pytest.fixture
def service(tmp_path):
    """Return a writable isolated glossary plane."""
    return GlossaryService.from_dir(tmp_path / "plane", read_only=False)


@pytest.mark.asyncio
async def test_gap_record_dismiss_purge_and_ordering(service: GlossaryService) -> None:
    """Gaps increment, dismissed rows stay hidden, and stale open rows purge."""
    assert await service.list_gaps() == []
    assert await service.record_gaps(["TROC", "KPI2"]) == 2
    assert await service.record_gaps(["TROC"]) == 1
    gaps = await service.list_gaps()
    assert [(gap.token, gap.count) for gap in gaps] == [("TROC", 2), ("KPI2", 1)]
    assert await service.dismiss_gap("KPI2")
    assert await service.record_gaps(["KPI2"]) == 0
    assert [gap.token for gap in await service.list_gaps()] == ["TROC"]
    future = datetime.now(timezone.utc) + timedelta(days=GAP_RETENTION_DAYS + 1)
    assert await service.purge_gaps(now=future) == 1


@pytest.mark.asyncio
async def test_promote_gap_adds_alias_and_removes_gap(service: GlossaryService) -> None:
    """Promoting a gap adds its token as an alias and removes the queue row."""
    await service.record_gaps(["TROC"])
    term_id = await service.promote_gap("TROC", GlossaryTerm(name="T-ROC", definition="The company."))
    term = await service.get_term(term_id)
    assert term is not None
    assert "TROC" in term.aliases
    assert await service.list_gaps() == []


def test_apostrophes_are_not_quotes():
    assert jargon_candidates("don't touch John's file, it's mine", []) == []
    assert jargon_candidates("what is 'the weekly sheet' here", []) == ["the weekly sheet"]


@pytest.mark.parametrize(
    "text",
    [
        'my password is "hunter2 secret"',
        "la contraseña es Verano2026x",
        "mi clave: 'abc-123'",
        "use api key QX7-TROC here",
        "export sk-proj-Ab12Cd34Ef56Gh78Ij90 now",
        "the id AKIAIOSFODNN7EXAMPLE",
        "ghp_16C7e42F292c6912E7710c838347Ae178B4a",
        "header eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.dozjgNryP4J3jVmNHl0w5N",
        "digest 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b",
        'card "4111 1111 1111 1111"',
        'open "https://u:p@host/x"',
        'write to "john.doe@acme.com"',
        "value Xk9fQ2mTz7Lp",
        # issue:49bf39f15331 — shapes the word tokenizer used to cut into harmless pieces
        "use wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY here",
        "I log in with Tr0ub4dor&3xK every day",
        'I log in with "Tr0ub4dor&3xK" every day',
        "it was Tr0ub4dor before",
        "try qWeRtYuIoP",
        "the seed JBSWY3DPEHPK3PXP stopped working",
        "my 2FA seed is jbswy3dp-ehpk",
        "check ACC-123456 status",
        "transfer to ES91 2100 0418 4502 0005 1332",
        "transfer to GB82WEST12345698765432 today",
        # issue:49bf39f15331 — keywords in a compound, another language or another Unicode form
        "dbpassword hunter2-prod",
        "DB_PASSWORD=hunter2-prod",
        "myApiKey abc-123",
        "client_secret abc-123",
        "minha senha hunter2-prod",
        unicodedata.normalize("NFD", "mi contraseña es hunter2-prod"),
        "ｐａｓｓｗｏｒｄ hunter2-prod",
        # ambiguous words followed by a value
        "my token is abc-123",
        "token: abc-123",
        "the token for ACME is Xy12-ab",
        "pin 4821-b",
        # review of TASK-5937: more spellings, a symbol at the end of the run
        "pw hunter2x",
        "passw0rd hunter2x",
        "mi contrasena es hunter2",
        "wachtwoord Abc1",
        "пароль Abc1",
        "it was Summer2024# last year",
    ],
)
def test_secret_looking_text_is_never_a_candidate(text):
    assert jargon_candidates(text, []) == []


@pytest.mark.parametrize(
    "text",
    [
        'my password is "hunter2 secret"',
        "why does sk-proj-AbCdEf1234567890XyZ fail",
        "is AKIAIOSFODNN7EXAMPLE valid",
    ],
)
def test_reported_secrets_of_the_first_review_stay_out(text):
    """issue:4f71498cf5c7: a quoted password and whole API keys never reach the queue."""
    assert jargon_candidates(text, []) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("how does the token bucket limit QPS for OAuth2Provider", ["QPS", "OAuth2Provider"]),
        ("pin the SKU-Map version", ["SKU-Map"]),
        ("what is a secret santa at T-ROC", ["T-ROC"]),
        ("la palabra clave SKU-Map", ["SKU-Map"]),
        ("seed data for SKU-Map", ["SKU-Map"]),
    ],
)
def test_ambiguous_words_do_not_silence_a_text(text, expected):
    """issue:49bf39f15331: token, pin, secret, clave and seed used as nouns keep the other candidates."""
    assert jargon_candidates(text, []) == expected


@pytest.mark.parametrize(
    "token",
    ["OAuth2Provider", "S3BucketPolicy", "ISO27001-2022", "CVE-2024-12345", "GPT4oMini", "IPv4Addr", "k8sCluster"],
)
def test_worded_identifiers_survive_the_secret_filter(token):
    """issue:49bf39f15331: identifiers made of words are jargon, whatever their length or digits."""
    assert jargon_candidates(f"explain {token} please", []) == [token]


def test_quoted_phrase_cap():
    kept = "minimum advertised price enforcement window"
    assert 40 < len(kept) <= 80
    assert jargon_candidates(f'what does "{kept}" mean', []) == [kept]
    too_long = "internationalization " * 4 + "window"
    assert len(too_long.split()) == 5 and len(too_long) > 80
    assert jargon_candidates(f'what does "{too_long}" mean', []) == []


def test_ordinary_jargon_survives_the_secret_filter():
    text = 'ask T-ROC about KPI2, SdrPlanner, sync-down and "the weekly sheet"'
    assert jargon_candidates(text, []) == ["T-ROC", "KPI2", "SdrPlanner", "sync-down", "the weekly sheet"]


@pytest.mark.parametrize(
    "text",
    [
        "mail JSmith99@acme.com about it",
        "maria.lopez@AcmeCorp.com",
        "open https://intranet.local/reset/AbC123xYz",
        "https://x.io/share?k=Zq9LmT4pRw",
        "see www.AcmeCorp.com/Q3-plan",
    ],
)
def test_unquoted_addresses_are_never_candidates(text):
    assert jargon_candidates(text, []) == []


@pytest.mark.asyncio
async def test_record_gaps_purges_stale_gaps_at_most_once_a_day(service: GlossaryService) -> None:
    """issue:59cf4e2e9cc5 — recording purges open gaps past retention without a manual purge."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert await service.record_gaps(["STALE"], now=start) == 1
    later = start + timedelta(days=GAP_RETENTION_DAYS + 10)
    assert await service.record_gaps(["FRESH"], now=later) == 1
    assert [gap.token for gap in await service.list_gaps()] == ["FRESH"]

    # A stale row appearing right after a purge waits for the next daily purge.
    async with service.store.glossary_transaction("test_insert_stale_gap") as conn:
        stamp = start.isoformat()
        await conn.execute(
            "INSERT INTO glossary_gaps (token, count, first_seen, last_seen, status) VALUES (?, 1, ?, ?, 'open')",
            ("OLD", stamp, stamp),
        )
    await service.record_gaps(["FRESH"], now=later + timedelta(hours=1))
    assert {gap.token for gap in await service.list_gaps()} == {"FRESH", "OLD"}
    await service.record_gaps(["FRESH"], now=later + timedelta(days=1, hours=1))
    assert [gap.token for gap in await service.list_gaps()] == ["FRESH"]


def test_long_text_records_nothing_and_stays_fast():
    """A run without "@" used to cost quadratic time in the address pattern."""
    assert jargon_candidates("SdrPlanner " * 400, []) == []
    started = time.perf_counter()
    assert jargon_candidates("a" * 200_000, []) == []
    assert jargon_candidates("KPI2 " + "a" * 3_900, []) == ["KPI2"]
    assert time.perf_counter() - started < 1.0
