"""Tool surfaces under test, all built on ``AbstractToolkit`` / ``AbstractTool``.

Four variants over the same :class:`~.kb.KnowledgeBackend`:

* ``atomic``          - 3 primitives, opaque errors (baseline).
* ``atomic_guided``   - 3 primitives, errors carry valid values and a hint.
* ``atomic_guarded``  - baseline plus a tool-level loop guard (duplicate-failure
  block + consecutive-failure exhaustion), i.e. the in-band half of the
  ``google-tool-loop-guards`` spec, applied above the client.
* ``facade``          - 1 composite tool; chaining, vocabulary and retries are code.

Every variant also carries the real ``to_json`` tool (``parrot.tools.json_tool``).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional

from parrot.tools.json_tool import ToJsonTool
from parrot.tools.toolkit import AbstractToolkit

from .kb import BackendError, KnowledgeBackend

Variant = Literal["atomic", "atomic_guided", "atomic_guarded", "facade"]
Outcome = Literal["ok", "empty", "error", "blocked"]


class CallLog:
    """Records every tool call the model issued and enforces the harness call cap.

    Args:
        cap: Maximum model-issued tool calls before the run is cancelled. The
            OpenAI, Anthropic and Bedrock ``ask()`` loops have no iteration
            limit of their own, so the harness needs one.
    """

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.calls: List[Dict[str, Any]] = []
        self.cap_hit: bool = False
        self.json_payloads: List[Any] = []
        self.owner: Optional["asyncio.Task[Any]"] = None

    async def admit(self) -> None:
        """Cancel the running cell when the model exceeds the call cap."""
        if len(self.calls) >= self.cap:
            self.cap_hit = True
            # Tools may run in a child task; cancel the cell's own task, not just this one.
            task = self.owner or asyncio.current_task()
            if task is not None:
                task.cancel()
            await asyncio.sleep(0)

    def record(self, tool: str, args: Dict[str, Any], outcome: Outcome, detail: str = "") -> None:
        """Append one model-issued call."""
        self.calls.append({"tool": tool, "args": args, "outcome": outcome, "detail": detail})

    def count(self, *outcomes: Outcome) -> int:
        """Number of recorded calls with one of ``outcomes``."""
        return sum(1 for c in self.calls if c["outcome"] in outcomes)


class LoopGuard:
    """Tool-level spiral guard: block repeated failures, exhaust a failing tool.

    Args:
        max_consecutive_failures: Failed or empty calls in a row after which a
            tool stops executing for the rest of the request.
    """

    def __init__(self, max_consecutive_failures: int = 3) -> None:
        self.max_consecutive_failures = max_consecutive_failures
        self._failed_signatures: set[str] = set()
        self._streak: Dict[str, int] = {}

    @staticmethod
    def _signature(tool: str, args: Dict[str, Any]) -> str:
        return f"{tool}:{json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)}"

    def verdict(self, tool: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Return a refusal payload when the call must not run, else ``None``."""
        if self._streak.get(tool, 0) >= self.max_consecutive_failures:
            return {
                "status": "tool_exhausted",
                "message": (
                    f"`{tool}` failed {self._streak[tool]} times in a row in this request and is now disabled. "
                    "Do not call it again. Answer now with what you have and state exactly what blocked you."
                ),
            }
        if self._signature(tool, args) in self._failed_signatures:
            return {
                "status": "duplicate_blocked",
                "message": (
                    f"This exact `{tool}` call already failed or returned nothing in this request. "
                    "Change the arguments or answer with what you have."
                ),
            }
        return None

    def observe(self, tool: str, args: Dict[str, Any], outcome: Outcome) -> None:
        """Update the failure streak and signature set after a call ran."""
        if outcome in ("error", "empty"):
            self._failed_signatures.add(self._signature(tool, args))
            self._streak[tool] = self._streak.get(tool, 0) + 1
        else:
            self._streak[tool] = 0


class TrackedToJsonTool(ToJsonTool):
    """The real ``to_json`` tool, recording the payload the model submitted."""

    def __init__(self, log: CallLog, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._log = log

    async def _execute(self, data: Any, **kwargs: Any) -> Any:
        """Record the payload, then delegate to the real implementation."""
        await self._log.admit()
        self._log.json_payloads.append(data)
        self._log.record("to_json", {"data": data}, "ok")
        return await super()._execute(data, **kwargs)


class AtomicKBToolkit(AbstractToolkit):
    """Enterprise entity and policy-document lookup toolkit (3 atomic primitives).

    Args:
        backend: Shared synthetic backend.
        log: Call recorder for the run.
        guided: Forward the backend's recovery hints to the model.
        guard: Optional tool-level loop guard.
    """

    name: str = "kb"
    description: str = "Enterprise entity and policy-document lookup toolkit."

    def __init__(
        self,
        *,
        backend: KnowledgeBackend,
        log: CallLog,
        guided: bool = False,
        guard: Optional[LoopGuard] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._backend = backend
        self._log = log
        self._guided = guided
        self._guard = guard

    async def _call(
        self, tool: str, args: Dict[str, Any], run: Callable[[], Awaitable[tuple[Outcome, Dict[str, Any], str]]]
    ) -> Dict[str, Any]:
        """Admit, guard, run and record one model-issued call."""
        await self._log.admit()
        if self._guard is not None:
            refusal = self._guard.verdict(tool, args)
            if refusal is not None:
                self._log.record(tool, args, "blocked", refusal["status"])
                return refusal
        try:
            outcome, payload, detail = await run()
        except BackendError as exc:
            self._log.record(tool, args, "error", exc.code)
            if self._guard is not None:
                self._guard.observe(tool, args, "error")
            if self._guided:
                return {"error": exc.code, **exc.hints}
            raise ValueError(exc.message) from exc
        self._log.record(tool, args, outcome, detail)
        if self._guard is not None:
            self._guard.observe(tool, args, outcome)
        return payload

    async def entity_card(self, entity_name: str) -> Dict[str, Any]:
        """Resolve an entity name or alias to its canonical entity card and namespace.

        Args:
            entity_name: Human-readable entity name, alias, or entity ID.
        """

        async def run() -> tuple[Outcome, Dict[str, Any], str]:
            rec = self._backend.resolve_entity(entity_name)
            card = {k: rec[k] for k in ("entity_id", "display_name", "canonical_namespace", "owner", "tags")}
            return "ok", card, rec["entity_id"]

        return await self._call("entity_card", {"entity_name": entity_name}, run)

    async def search_docs(
        self,
        namespace: str,
        query: str,
        category: Optional[str] = None,
        entity_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Search runbooks and policies inside a namespace.

        Args:
            namespace: Canonical document namespace (from ``entity_card``).
            query: Search query terms.
            category: Optional document category filter.
            entity_id: Optional entity identifier to narrow results.
        """
        args = {"namespace": namespace, "query": query, "category": category, "entity_id": entity_id}

        async def run() -> tuple[Outcome, Dict[str, Any], str]:
            res = self._backend.search(namespace, query, category, entity_id)
            payload: Dict[str, Any] = {"hits": res.hits, "total": len(res.hits)}
            if res.hits:
                return "ok", payload, f"hits={len(res.hits)}"
            if self._guided:
                payload.update({"error": res.reason, **res.hints})
            return "empty", payload, res.reason

        return await self._call("search_docs", args, run)

    async def read_doc(self, doc_id: str) -> Dict[str, Any]:
        """Read the full contents and structured policy fields of a document by ID.

        Args:
            doc_id: Exact document identifier returned by ``search_docs``.
        """

        async def run() -> tuple[Outcome, Dict[str, Any], str]:
            return "ok", self._backend.read(doc_id), doc_id

        return await self._call("read_doc", {"doc_id": doc_id}, run)


class FacadeKBToolkit(AbstractToolkit):
    """Single-call composite lookup: entity -> candidate documents, resolved in code.

    The facade owns plumbing (id/namespace chaining), closed vocabularies (read
    from ``backend.schema()``) and the retry ladder. It leaves the semantic
    choice to the model by returning every candidate document it found.

    Args:
        backend: Shared synthetic backend.
        log: Call recorder for the run.
        max_documents: Upper bound of candidate documents returned.
    """

    name: str = "kb_facade"
    description: str = "Single-call entity policy lookup toolkit."

    def __init__(self, *, backend: KnowledgeBackend, log: CallLog, max_documents: int = 4, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._backend = backend
        self._log = log
        self._max_documents = max_documents

    async def lookup_entity_policies(self, entity_name: str, topic: str) -> Dict[str, Any]:
        """Resolve an entity and return the full policy documents relevant to a topic, in one call.

        Returns every candidate document found for the entity; pick the one that answers the question.

        Args:
            entity_name: Entity name, alias, or ID, as the user wrote it.
            topic: Policy or runbook topic, in any language.
        """
        args = {"entity_name": entity_name, "topic": topic}
        await self._log.admit()
        try:
            rec = self._backend.resolve_entity(entity_name)
        except BackendError as exc:
            self._log.record("lookup_entity_policies", args, "error", exc.code)
            # A terminal, self-explanatory result: nothing here invites a blind retry.
            return {"status": "entity_not_resolved", "reason": exc.code, **exc.hints}

        keywords: List[str] = []
        for kw in [*(t for t in topic.lower().replace(",", " ").split() if len(t) >= 3), *rec["tags"]]:
            if kw not in keywords:
                keywords.append(kw)

        found: Dict[str, Dict[str, Any]] = {}
        attempts = 0
        for category in self._backend.schema()["categories"]:
            for kw in keywords:
                attempts += 1
                try:
                    res = self._backend.search(rec["canonical_namespace"], kw, category, rec["entity_id"])
                except BackendError:
                    continue
                for hit in res.hits:
                    found.setdefault(hit["doc_id"], hit)
        entity = {k: rec[k] for k in ("entity_id", "display_name", "canonical_namespace", "owner")}
        if not found:
            self._log.record("lookup_entity_policies", args, "empty", f"attempts={attempts}")
            return {
                "status": "no_documents",
                "entity": entity,
                "searched_keywords": keywords,
                "message": "No document matches. Retrying will not help; tell the user nothing was found.",
            }
        documents = [self._backend.read(doc_id) for doc_id in list(found)[: self._max_documents]]
        self._log.record("lookup_entity_policies", args, "ok", f"docs={len(documents)} attempts={attempts}")
        return {"status": "ok", "entity": entity, "documents": documents}


_ANSWER_RULES = (
    "Cuando tengas los 4 datos: primero llama a `to_json` con un objeto JSON con exactamente estas claves: "
    "`approval_threshold_eur`, `escalation_channel`, `sla_hours`, `override_code`; después responde al usuario "
    "de forma concisa con los 4 datos. "
    "Si no consigues los datos, NO llames a `to_json`: explica qué intentaste y qué te bloqueó."
)

SYSTEM_PROMPTS: Dict[str, str] = {
    "atomic": (
        "Eres un asistente operativo de FinOps. Nunca inventes cifras ni códigos.\n"
        "Para responder sobre políticas o runbooks de una entidad sigue estos pasos:\n"
        "1. `entity_card` con el nombre de la entidad para obtener su `canonical_namespace`.\n"
        "2. `search_docs` con ese namespace y una consulta para encontrar el `doc_id` relevante.\n"
        "3. `read_doc` con el `doc_id` para leer los valores exactos.\n" + _ANSWER_RULES
    ),
    "facade": (
        "Eres un asistente operativo de FinOps. Nunca inventes cifras ni códigos.\n"
        "Usa `lookup_entity_policies` para obtener, en una sola llamada, los documentos de política de una "
        "entidad; elige el documento que responde a la pregunta.\n" + _ANSWER_RULES
    ),
}

USER_QUERY = (
    "Para el equipo de billing europeo de Meridian, necesito los 4 datos exactos del runbook de reembolsos y "
    "escalamiento de IVA: (1) límite de aprobación en EUR, (2) canal de escalamiento L2, (3) SLA en horas y "
    "(4) código de override de emergencia."
)


def build_tools(variant: Variant, backend: KnowledgeBackend, log: CallLog) -> tuple[List[Any], str]:
    """Return ``(tools, system_prompt)`` for one variant."""
    if variant == "facade":
        tools = FacadeKBToolkit(backend=backend, log=log).get_tools()
        prompt = SYSTEM_PROMPTS["facade"]
    else:
        guard = LoopGuard() if variant == "atomic_guarded" else None
        tools = AtomicKBToolkit(backend=backend, log=log, guided=variant == "atomic_guided", guard=guard).get_tools()
        prompt = SYSTEM_PROMPTS["atomic"]
    return [*tools, TrackedToJsonTool(log)], prompt
