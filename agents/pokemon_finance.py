"""PokemonFinance — P&L analyst for T-ROC's Pokémon (TPCi) Automated Retail program.

Checks the monthly program P&L against Amendment #1 to SOW #2 (billing gaps,
margin, variances). The identity (role, contract terms, account mapping, sign
convention, required checks) lives in ``agents/pokemon_finance/identity/*.md``
and the report format in the ``pnl_contract_summary`` skill under
``agents/pokemon_finance/skills/``. Both hot-reload on edit.

Agent Memory (episodic + user knowledge) persists in one SQLite file, by default
``agents/pokemon_finance/memory/agent_memory.sqlite``. Internal terms are defined
in the glossary plane ``agents/pokemon_finance/glossary/``, built from the term
files in ``glossary/terms/`` with
``wikitoolkit glossary import agents/pokemon_finance/glossary/terms --dir agents/pokemon_finance/glossary``.
"""

import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, Dict, List, Optional, Union
from zoneinfo import ZoneInfo

from aiohttp import web
from navconfig import config
from parrot.bots.data import PandasAgent
from parrot.bots.mixins import GlossaryMixin, IdentityMixin
from parrot.registry import register_agent
from parrot.scheduler import ScheduleType, schedule
from parrot.skills import SkillRegistryMixin

AGENT_DIR = Path(__file__).resolve().parent / "pokemon_finance"

#: SQLite file shared by the episodic and user-knowledge stores.
MEMORY_PATH = Path(
    config.get("POKEMON_FINANCE_MEMORY_PATH", fallback=str(AGENT_DIR / "memory" / "agent_memory.sqlite"))
)

# Daily podcast job settings. Read at import time because @schedule
# captures hour/minute/timezone when the class body is evaluated.
#: Comma- or semicolon-separated email addresses.
DAILY_RECIPIENTS_ENV = "POKEMON_FINANCE_RECIPIENTS"
DAILY_TZ = config.get("POKEMON_FINANCE_TZ", fallback="America/New_York")
DAILY_HOUR = int(config.get("POKEMON_FINANCE_DAILY_HOUR", fallback=8))
DAILY_MINUTE = int(config.get("POKEMON_FINANCE_DAILY_MINUTE", fallback=0))
#: Fixed service identity of the daily job: its episodes are grouped under it and the
#: job recalls up to `max_episodic_recall` earlier daily reports. Never a real user.
DAILY_JOB_USER_ID = "scheduler:daily_podcast"

#: Provisional KPI set for the daily report — replace once the final list is agreed.
DAILY_KPIS: List[str] = [
    "Net program contribution vs budget ($ and %)",
    "Staffing revenue (40105) as % of the $1,404,566.39 full run-rate, with implied headcount",
    "Labor gross margin and margin % vs budget",
    "Pass-through recovery % (billed vs cost for travel and warehouse/building)",
    "Total unrecovered cost (billing gaps) in $",
    "Number of accounts flagged in the variance table (> 5% or > $10,000)",
]

DAILY_REPORT_PROMPT = """Prepare today's daily report on the Pokémon (TPCi) P&L.

Load `pokemon_projections_exec_detail` and use the latest Period / projection_date.
Compute only the figures these KPIs need, every number from the data (contract terms and account mapping are in your
instructions). Do not run the full monthly contract review.

Write the report in this structure:
1. Executive summary: at most 5 short sentences covering net result, biggest gap and biggest risk.
2. KPIs: one line per KPI with its value and a one-line comment:
{kpis}
3. Top 3 action items ranked by $ impact, each with an owner type (Billing, FP&A, Ops, Contracts).

Rules: use only numbers from the data, round to cents, write amounts as $1,234,567.89, state assumptions, and flag contract
ambiguities for Contracts/Legal instead of giving legal conclusions. Write plain prose without
tables: this text is also read aloud as a podcast."""


@register_agent(name="pokemon_finance", at_startup=True)
class PokemonFinance(GlossaryMixin, IdentityMixin, SkillRegistryMixin, PandasAgent):
    """Contract-compliance and margin analyst for the Pokémon (TPCi) P&L."""

    agent_id: str = "pokemon_finance"
    # Temporary workaround until FEAT-931 (TASK-5844) lands on dev: gemini-3.8-flash
    # hits a 30-90s constrained-decoding TTFT stall under combined_mode with
    # PandasAgentResponse, whereas gemini-3.6-flash completes in ~2s.
    model = "gemini-3.6-flash"
    temperature = 0

    #: Execution mode for the internal `python_repl_pandas` tool. "worker" is the
    #: sandboxed worker-process default (FEAT-750 fixed the pyarrow DataFrame
    #: transport that forced the old "inprocess" workaround).
    python_repl_execution_mode: ClassVar[str] = "worker"

    # Identity split into agents/pokemon_finance/identity/*.md
    enable_identity: bool = True
    identity_dir = AGENT_DIR / "identity"

    # Explicit skills path: SkillRegistryMixin resolves AGENTS_DIR/{self.name}/skills,
    # so a display name such as "Pokemon Finance" would miss agents/pokemon_finance/skills.
    skill_paths: List[Path] = [AGENT_DIR / "skills"]
    enable_skill_registry: bool = True
    skill_registry_expose_tools: bool = True
    skill_registry_inject_context: bool = True
    skill_registry_auto_extract: bool = False
    skill_registry_max_context_skills: int = 3

    # Agent Memory (FEAT-892). PandasAgent -> BasicAgent already inherits
    # AgentMemoryMixin, so only the flags are set here: listing the mixin again
    # as a base breaks the MRO. Relevant skills stay with SkillRegistryMixin
    # (skill_registry_inject_context); enabling `include_relevant_skills` here too
    # would inject the same skills twice.
    enable_episodic_memory: bool = True
    enable_user_memory: bool = True
    agent_memory_config: Dict[str, Any] = {
        "storage_path": str(MEMORY_PATH),
        "episodic_embedding": {"local_files_only": True},
        "max_episodic_recall": 3,
        "max_episodic_warnings": 3,
        "max_user_records": 20,
    }

    # Glossary (FEAT-917): definitions of internal terms found in the question are
    # appended to that call's system prompt. Plane: agents/pokemon_finance/glossary/.
    glossary_enabled: bool = True
    glossary_fuzzy: bool = True
    glossary_record_gaps: bool = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Pin the REPL execution mode unless the caller overrides it."""
        kwargs["python_repl_execution_mode"] = (
            kwargs.get("python_repl_execution_mode") or self.python_repl_execution_mode
        )
        super().__init__(*args, **kwargs)

    async def configure(
        self,
        app: Optional[web.Application] = None,
        queries: Optional[Union[List[str], dict]] = None,
    ) -> None:
        """Register the P&L datasets, then run base (incl. Agent Memory), identity and skill setup."""
        # The SQLite memory backend does not create its parent directory.
        MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        dm = self._dataset_manager
        # Read slug. Never register `pokemon_projections_exec_detail_load`: it is a
        # `multi` ETL job that appends this slug's result into
        # troc.financial_projection_detail, so fetching it would write to prod.
        dm.add_query(
            name="pokemon_projections_exec_detail",
            query_slug="pokemon_projections_exec_detail",
            description=(
                "Monthly P&L lines of the Pokémon (TPCi) Automated Retail program, "
                "one row per account and period. Columns: Program, Period, Account, "
                "Amount (current projection/actual), Division, Subsidiary, "
                "Forecast/Budget (budget), projection_date, inserted_at. "
                "Computed live for the current month. Primary source for the "
                "contract-compliance analysis."
            ),
            usage_guidance={
                "do": [
                    "Contract compliance checks per account (40105-40108, 50xxx)",
                    "Amount vs Forecast/Budget variance per account",
                    "Month-over-month comparison by Period / projection_date",
                ],
                "dont": [
                    "Do not mix projection_date snapshots: use the latest unless asked",
                ],
            },
        )
        await dm.add_table_source(
            name="financial_projection_detail",
            table="troc.financial_projection_detail",
            driver="pg",
            description=(
                "Daily snapshots of the Pokémon P&L lines (same columns as "
                "pokemon_projections_exec_detail, one snapshot per projection_date). "
                "In SQL use: troc.financial_projection_detail"
            ),
            usage_guidance={
                "do": [
                    "Compare snapshots across projection_date (how a line moved day over day)",
                    "Month-over-month history of the P&L lines",
                ],
            },
        )
        await super().configure(app=app, queries=queries)
        await self._configure_identity()
        await self._configure_skill_registry()

    # ------------------------------------------------------------------
    # Scheduled job — daily report → podcast → email
    # ------------------------------------------------------------------

    @staticmethod
    def daily_recipients() -> List[str]:
        """Read the daily podcast recipients from the environment.

        Returns:
            Email addresses from ``POKEMON_FINANCE_RECIPIENTS`` (comma- or
            semicolon-separated); empty when the variable is unset.
        """
        raw = config.get(DAILY_RECIPIENTS_ENV, fallback="") or ""
        return [addr.strip() for addr in re.split(r"[,;]", raw) if addr.strip()]

    @schedule(
        schedule_type=ScheduleType.CRON,
        hour=DAILY_HOUR,
        minute=DAILY_MINUTE,
        timezone=DAILY_TZ,
    )
    async def daily_executive_podcast(self, recipients: Optional[List[str]] = None) -> Dict[str, Any]:
        """Generate the daily P&L report, turn it into a podcast and email both.

        Steps: ask the agent for an executive summary plus the KPIs in
        :data:`DAILY_KPIS`, pass that text to :meth:`speech_report` to build
        the podcast audio, then email the report with the audio attached.
        The report runs as :data:`DAILY_JOB_USER_ID`, so Agent Memory keeps the
        job's episodes under that service identity, apart from real users.
        Never raises: a scheduled job that throws only produces noise.

        Args:
            recipients: Override the recipients from ``POKEMON_FINANCE_RECIPIENTS``.

        Returns:
            Dict with ``status`` (``ok`` / ``partial`` / ``error``), ``emailed``,
            ``podcast_path``, ``script_path`` and ``reason`` / ``error`` when relevant.
        """
        outcome: Dict[str, Any] = {
            "status": "ok",
            "emailed": False,
            "podcast_path": None,
            "script_path": None,
            "reason": None,
        }
        try:
            to = recipients if recipients is not None else self.daily_recipients()
            if not to:
                outcome["status"] = "partial"
                outcome["reason"] = f"no recipients configured ({DAILY_RECIPIENTS_ENV} is empty)"
                self.logger.warning("Daily podcast skipped: %s", outcome["reason"])
                return outcome

            # 1. Report text
            kpis = "\n".join(f"   - {kpi}" for kpi in DAILY_KPIS)
            ai_msg = await self.ask(question=DAILY_REPORT_PROMPT.format(kpis=kpis), user_id=DAILY_JOB_USER_ID)
            report_text = (ai_msg.to_text or "").strip()
            if not report_text:
                outcome["status"] = "error"
                outcome["error"] = "the report came back empty"
                self.logger.error("Daily podcast aborted: %s", outcome["error"])
                return outcome

            # 2. Podcast audio. A failure here still sends the text report.
            files: List[Path] = []
            try:
                speech = await self.speech_report(report=report_text)
                outcome["script_path"] = speech.get("script_path")
                outcome["podcast_path"] = speech.get("podcast_path")
                if outcome["podcast_path"]:
                    files.append(Path(outcome["podcast_path"]))
            except Exception as exc:  # noqa: BLE001 — still deliver the text report
                outcome["status"] = "partial"
                outcome["reason"] = f"podcast generation failed: {exc}"
                self.logger.error("Daily podcast generation failed: %s", exc, exc_info=True)

            # 3. Email (send_email never raises; read its status back)
            today = datetime.now(ZoneInfo(DAILY_TZ)).strftime("%Y-%m-%d")
            result = await self.send_email(
                message=report_text,
                recipients=to,
                subject=f"Pokémon (TPCi) P&L — Daily Executive Podcast — {today}",
                report=SimpleNamespace(files=files),
            )
            outcome["emailed"] = self.notification_succeeded(result)
            if not outcome["emailed"]:
                outcome["status"] = "partial"
                outcome["reason"] = (result or {}).get("error") or "email delivery failed"
                self.logger.error("Daily podcast email failed: %s", outcome["reason"])
        except Exception as exc:  # noqa: BLE001 — scheduled job must not raise
            outcome["status"] = "error"
            outcome["error"] = str(exc)
            self.logger.error("Daily podcast job failed: %s", exc, exc_info=True)
        return outcome
