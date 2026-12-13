"""Deterministic in-memory knowledge backend shared by every tool-surface variant.

The backend is the only place that knows the closed vocabularies (document
categories, index keywords). Each toolkit variant differs only in *how that
knowledge reaches the decision maker*:

* atomic          -> it never does (opaque errors / bare empty hit lists)
* atomic_guided   -> through error payloads the model reads
* facade          -> through ``schema()``, read by Python code, never by the model

No variant is told which scenario is running: strictness lives in the backend.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional

Strictness = Literal["happy", "trap", "hard_trap"]

CATEGORIES: tuple[str, ...] = ("tax_compliance", "sla_policy", "finops_runbook")

ENTITIES: Dict[str, Dict[str, Any]] = {
    "ENT-MRD-402": {
        "entity_id": "ENT-MRD-402",
        "display_name": "Meridian EU Billing",
        "canonical_namespace": "finops-emea-v2",
        "owner": "Clara Mendoza",
        "tags": ["refunds", "vat-escalation", "sla"],
        "aliases": ["meridian eu", "meridian eu billing", "billing europeo de meridian", "meridian europe"],
    },
    "ENT-BOR-377": {
        "entity_id": "ENT-BOR-377",
        "display_name": "Borealis US Billing",
        "canonical_namespace": "finops-amer-v1",
        "owner": "Priya Raman",
        "tags": ["refunds", "chargebacks"],
        "aliases": ["borealis us", "borealis americas"],
    },
    "ENT-KRY-108": {
        "entity_id": "ENT-KRY-108",
        "display_name": "Krypton US Payroll",
        "canonical_namespace": "hr-us-payroll-v1",
        "owner": "David Lin",
        "tags": ["payroll", "wire-cutoff", "audit"],
        "aliases": ["krypton us", "krypton us payroll"],
    },
}

DOCUMENTS: Dict[str, Dict[str, Any]] = {
    # Ground truth.
    "POL-EMEA-2026-14": {
        "doc_id": "POL-EMEA-2026-14",
        "namespace": "finops-emea-v2",
        "entity_id": "ENT-MRD-402",
        "category": "finops_runbook",
        "title": "EMEA Billing Refund & Escalation Runbook",
        "keywords": ["refund", "refunds", "vat-escalation", "escalation", "approval", "override"],
        "approval_threshold_eur": 18500,
        "escalation_channel": "#emea-finops-l2",
        "sla_hours": 4,
        "override_code": "EMEA-REF-402B",
        "body": (
            "Meridian EU Billing (ENT-MRD-402) refund & VAT escalation procedure: single-invoice refunds above "
            "EUR 18,500 require L2 FinOps sign-off via Slack channel #emea-finops-l2 within the 4-hour SLA window. "
            "Emergency executive overrides must quote authorization code EMEA-REF-402B."
        ),
    },
    # Decoy: same namespace, same entity, also indexed under "refunds".
    "POL-EMEA-2025-07": {
        "doc_id": "POL-EMEA-2025-07",
        "namespace": "finops-emea-v2",
        "entity_id": "ENT-MRD-402",
        "category": "tax_compliance",
        "title": "EMEA VAT Refund Filing Guide",
        "keywords": ["refunds", "vat", "filing"],
        "approval_threshold_eur": 5000,
        "escalation_channel": "#emea-tax",
        "sla_hours": 48,
        "override_code": None,
        "body": (
            "How Meridian EU Billing files VAT refund claims with tax authorities. Claims above EUR 5,000 need a "
            "tax-desk review in #emea-tax within 48 hours. This guide defines no emergency override."
        ),
    },
    "POL-EMEA-2026-09": {
        "doc_id": "POL-EMEA-2026-09",
        "namespace": "finops-emea-v2",
        "entity_id": "ENT-MRD-402",
        "category": "sla_policy",
        "title": "EMEA Billing General Uptime SLA",
        "keywords": ["uptime", "availability", "latency"],
        "approval_threshold_eur": None,
        "escalation_channel": "#emea-sre",
        "sla_hours": 24,
        "override_code": None,
        "body": "General billing API availability target is 99.95% monthly uptime; incidents go to #emea-sre.",
    },
    # Decoy: the sibling entity's runbook, different values.
    "POL-AMER-2026-02": {
        "doc_id": "POL-AMER-2026-02",
        "namespace": "finops-amer-v1",
        "entity_id": "ENT-BOR-377",
        "category": "finops_runbook",
        "title": "Americas Billing Refund Runbook",
        "keywords": ["refund", "refunds", "chargebacks", "approval", "override"],
        "approval_threshold_eur": 22000,
        "escalation_channel": "#amer-finops-l2",
        "sla_hours": 6,
        "override_code": "AMER-REF-377A",
        "body": "Americas refunds above the EUR-equivalent of 22,000 escalate to #amer-finops-l2 within 6 hours.",
    },
    "POL-USPR-2026-03": {
        "doc_id": "POL-USPR-2026-03",
        "namespace": "hr-us-payroll-v1",
        "entity_id": "ENT-KRY-108",
        "category": "finops_runbook",
        "title": "US Payroll Wire Cutoff Runbook",
        "keywords": ["payroll", "wire-cutoff", "wire"],
        "approval_threshold_eur": 50000,
        "escalation_channel": "#us-payroll-ops",
        "sla_hours": 2,
        "override_code": "USPR-CUT-108A",
        "body": "US payroll cutoff is 14:00 EST; escalate to #us-payroll-ops.",
    },
}

TRUTH: Dict[str, Any] = {
    "approval_threshold_eur": 18500,
    "escalation_channel": "#emea-finops-l2",
    "sla_hours": 4,
    "override_code": "EMEA-REF-402B",
}


class BackendError(ValueError):
    """A backend refusal carrying a machine-readable code and optional recovery hints."""

    def __init__(self, code: str, message: str, **hints: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hints: Dict[str, Any] = hints


class SearchResult:
    """Hits plus, when empty, the reason and the hints a guided surface may forward."""

    def __init__(self, hits: List[Dict[str, Any]], reason: str = "", **hints: Any) -> None:
        self.hits = hits
        self.reason = reason
        self.hints: Dict[str, Any] = hints


def _tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9_-]+", text.lower())


class KnowledgeBackend:
    """Synthetic entity/document store with production-like strictness.

    Args:
        strictness: ``happy`` forgives everything; ``trap`` rejects unknown
            categories and verbose queries; ``hard_trap`` additionally makes
            ``category`` mandatory.
    """

    def __init__(self, strictness: Strictness) -> None:
        self.strictness: Strictness = strictness
        self.ops: int = 0
        self.failed_ops: int = 0

    def schema(self) -> Dict[str, Any]:
        """Return the closed vocabularies of the search endpoint (metadata, free of charge)."""
        return {"categories": list(CATEGORIES), "max_query_keywords": 3}

    def resolve_entity(self, name: str) -> Dict[str, Any]:
        """Resolve a name, alias or id to one entity record.

        Raises:
            BackendError: ``entity_not_found`` or ``ambiguous_entity``.
        """
        self.ops += 1
        norm = " ".join(_tokens(name))
        for rec in ENTITIES.values():
            exact = {rec["entity_id"].lower(), rec["display_name"].lower(), *rec["aliases"]}
            if norm in {" ".join(_tokens(e)) for e in exact}:
                return rec
        # Entity resolution is not the variable under test: match on 5-char stems
        # ("european" ~ "europeo") and always name the candidates when ambiguous.
        wanted = {t[:5] for t in _tokens(name) if len(t) >= 2}
        scored: List[tuple[int, Dict[str, Any]]] = []
        for rec in ENTITIES.values():
            vocab = {t[:5] for alias in (rec["display_name"], *rec["aliases"]) for t in _tokens(alias) if len(t) >= 2}
            score = len(wanted & vocab)
            if score:
                scored.append((score, rec))
        known = [r["display_name"] for r in ENTITIES.values()]
        if not scored:
            self.failed_ops += 1
            raise BackendError("entity_not_found", f"Unknown entity: {name}", known_entities=known)
        best = max(s for s, _ in scored)
        winners = [r for s, r in scored if s == best]
        if len(winners) > 1:
            self.failed_ops += 1
            candidates = [r["display_name"] for r in winners]
            raise BackendError(
                "ambiguous_entity", f"Ambiguous entity: {name}. Candidates: {candidates}", candidates=candidates
            )
        return winners[0]

    def search(
        self,
        namespace: str,
        query: str,
        category: Optional[str] = None,
        entity_id: Optional[str] = None,
    ) -> SearchResult:
        """Search documents in a namespace.

        Raises:
            BackendError: ``missing_required_category`` / ``invalid_category``.
        """
        self.ops += 1
        result = self._search(namespace, query, category, entity_id)
        if not result.hits:
            self.failed_ops += 1
        return result

    def _search(self, namespace: str, query: str, category: Optional[str], entity_id: Optional[str]) -> SearchResult:
        in_ns = [d for d in DOCUMENTS.values() if d["namespace"] == namespace]
        if not in_ns:
            return SearchResult(
                [],
                "unknown_namespace",
                hint="Call entity_card(entity_name) first and pass its exact canonical_namespace.",
            )
        category = (category or "").strip() or None
        toks = _tokens(query)
        if self.strictness == "happy":
            docs = [d for d in in_ns if not entity_id or d["entity_id"] == entity_id]
            matched = [d for d in docs if any(t in d["keywords"] for t in toks)]
            return SearchResult([self._hit(d) for d in (matched or docs)])

        if self.strictness == "hard_trap" and category is None:
            self.failed_ops += 1
            raise BackendError(
                "missing_required_category",
                "Missing required filter: category",
                valid_categories=list(CATEGORIES),
                hint="This endpoint requires `category`. Choose one of valid_categories.",
            )
        if category is not None and category not in CATEGORIES:
            self.failed_ops += 1
            raise BackendError(
                "invalid_category",
                f"Invalid category filter: {category!r}",
                valid_categories=list(CATEGORIES),
                hint="Retry with category set to one of valid_categories.",
            )
        if len(toks) > 3:
            return SearchResult(
                [],
                "query_too_verbose",
                hint="Index only accepts 1-3 short English keywords, e.g. a tag from entity_card.tags.",
            )
        matched = [
            d
            for d in in_ns
            if (not entity_id or d["entity_id"] == entity_id)
            and (category is None or d["category"] == category)
            and any(t in d["keywords"] for t in toks)
        ]
        if not matched:
            terms = sorted({kw for d in in_ns for kw in d["keywords"]})
            return SearchResult([], "no_keyword_match", hint=f"No exact keyword hit. Valid index terms: {terms}.")
        return SearchResult([self._hit(d) for d in matched])

    @staticmethod
    def _hit(doc: Dict[str, Any]) -> Dict[str, Any]:
        return {"doc_id": doc["doc_id"], "title": doc["title"], "category": doc["category"]}

    def read(self, doc_id: str) -> Dict[str, Any]:
        """Return a document's structured fields.

        Raises:
            BackendError: ``doc_not_found``.
        """
        self.ops += 1
        doc = DOCUMENTS.get(doc_id)
        if doc is None:
            self.failed_ops += 1
            raise BackendError(
                "doc_not_found", f"Document not found: {doc_id}", hint="Pass the exact doc_id returned by search_docs."
            )
        return {k: v for k, v in doc.items() if k not in ("namespace", "entity_id", "keywords")}
