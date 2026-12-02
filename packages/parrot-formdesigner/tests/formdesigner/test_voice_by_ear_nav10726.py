"""NAV-10726 — a voice form must work by ear: rejection, options and review are spoken.

Fixture: ``tests/fixtures/generic_kiosk_visit_staging.json`` is a real form (FieldSync staging,
programme ``flexroc``, read-only GET of ``/formtypes/program/forms/<uid>``). It is an adopted legacy
form: its yes/no follow-ups are ``depends_on`` rules that compare a boolean answer with ``"0"``.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from parrot_formdesigner.audio.engine import AudioFormSession
from parrot_formdesigner.audio.events import (
    AnswerAccepted,
    AnswerRejected,
    PlanReady,
    Question,
    ReviewPrompt,
    StartSession,
    Synthesize,
    TranscriptReady,
)
from parrot_formdesigner.audio.models import AudioFormManifest, AudioSessionState
from parrot_formdesigner.audio.narration.engine import Narrator
from parrot_formdesigner.audio.narration.lexicon import load_lexicon
from parrot_formdesigner.core.constraints import ConditionOperator, FieldCondition
from parrot_formdesigner.core.options import FieldOption
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection
from parrot_formdesigner.core.types import FieldType
from parrot_formdesigner.core.voice import VoiceFormConfig
from parrot_formdesigner.renderers.audio import AudioFormRenderer
from parrot_formdesigner.services.rule_evaluator import _eval_condition

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "generic_kiosk_visit_staging.json"


def _real_form() -> FormSchema:
    return FormSchema.model_validate(json.loads(FIXTURE.read_text()))


def _session(
    form: FormSchema, *, locale: str = "en", cfg: VoiceFormConfig | None = None
) -> tuple[AudioFormSession, list]:
    questions = AudioFormRenderer().split_into_questions(form, locale=locale)
    manifest = AudioFormManifest(
        form_uid=str(form.form_uid),
        title="F",
        total_questions=len(questions),
        questions=questions,
        ws_endpoint="/ws",
        locale=locale,
    )
    state = AudioSessionState(session_id="sess", form_uid=str(form.form_uid), user_id="u", manifest=manifest)
    session = AudioFormSession(
        form=form,
        manifest=manifest,
        cfg=cfg or VoiceFormConfig(max_questions=None),
        narrator=Narrator(locale),
        lexicon=load_lexicon(locale),
        state=state,
        llm_cfg=None,
    )
    out = session.handle(
        StartSession(type="start_session", form_uid=str(form.form_uid), locale=locale, protocol_version=2)
    )
    return session, list(out)


def _advance(session: AudioFormSession) -> list:
    plan, delta = asyncio.run(
        # resolution=None: the planner evaluates the form's own rules (the production path).
        session.planner.replan(session.state.answers, locale=session.state.locale, resolution=None)
    )
    return session.handle(PlanReady(type="_plan_ready", plan=plan, delta=delta.model_dump()))


def _tr(field_id: str, text: str) -> TranscriptReady:
    return TranscriptReady(
        type="_transcript", field_id=field_id, text=text, confidence=0.95, audio_mime="audio/webm", audio_bytes_len=3
    )


def _synth_texts(outputs: list) -> dict[str, str]:
    texts: dict[str, str] = {}
    for o in outputs:
        if isinstance(o, Synthesize):
            texts.update(o.texts)
    return texts


def _say(session: AudioFormSession, field_id: str, text: str, log: list) -> list:
    out = list(session.handle(_tr(field_id, text)))
    log.extend(out)
    if any(isinstance(o, AnswerAccepted) for o in out):
        more = _advance(session)
        log.extend(more)
        out.extend(more)
    return out


def _by_uid(form: FormSchema, field_id: str) -> str:
    for section in form.sections:
        for f in section.fields:
            if f.field_id == field_id:
                return str(f.field_uid)
    raise KeyError(field_id)


# ---- 1. the rejection is spoken and names the options -----------------------------------------
def test_boolean_no_match_rejection_is_spoken_with_yes_or_no() -> None:
    form = _real_form()
    s, log = _session(form)
    log += _advance(s)
    _say(s, "field_10853", "Maria Lopez", log)
    out = _say(s, "field_10854", "maybe", log)
    rej = next(o for o in out if isinstance(o, AnswerRejected))
    uid = _by_uid(form, "field_10854")
    assert rej.code == "NO_MATCH"
    assert rej.audio_keys == ["sys:no_match", f"q:{uid}:reject"]
    texts = _synth_texts(log)
    # sys:no_match was synthesised at session start; the options segment goes out in a
    # Synthesize that comes BEFORE the AnswerRejected (the handler runs items in order).
    assert texts["sys:no_match"]
    synth_at = next(i for i, o in enumerate(out) if isinstance(o, Synthesize) and f"q:{uid}:reject" in o.texts)
    assert synth_at < out.index(rej)
    assert texts[f"q:{uid}:reject"] == "Please answer yes or no."
    assert "yes or no" in rej.error
    wire = rej.to_wire()
    assert wire["audio_keys"] == rej.audio_keys and wire["type"] == "answer_rejected"
    # A second rejection of the same question reuses the cached segment (no second synthesis).
    again = _say(s, "field_10854", "perhaps", log)
    assert next(o for o in again if isinstance(o, AnswerRejected)).audio_keys == rej.audio_keys
    assert not any(isinstance(o, Synthesize) for o in again)


def _select_form(*, enumerate_meta: str | None, options: list[FieldOption]) -> FormSchema:
    meta = {"voice": {"enumerate": enumerate_meta}} if enumerate_meta else None
    fields = [
        FormField(
            field_id="color", field_type=FieldType.SELECT, label="Color", required=True, options=options, meta=meta
        ),
        FormField(field_id="note", field_type=FieldType.TEXT, label="Note", required=False),
    ]
    return FormSchema(form_id="f", title="F", sections=[FormSection(section_id="s1", title="S", fields=fields)])


@pytest.mark.parametrize("enumerate_meta", [None, "always", "count_only"])
def test_select_no_match_rejection_names_the_enabled_labels(enumerate_meta: str | None) -> None:
    opts = [
        FieldOption(value="r", label="Red"),
        FieldOption(value="g", label="Green", disabled=True),
        FieldOption(value="b", label="Blue"),
    ]
    form = _select_form(enumerate_meta=enumerate_meta, options=opts)
    s, log = _session(form)
    log += _advance(s)
    out = _say(s, "color", "purple elephant", log)
    rej = next(o for o in out if isinstance(o, AnswerRejected))
    uid = _by_uid(form, "color")
    assert rej.audio_keys == ["sys:no_match", f"q:{uid}:reject"]
    reject_text = _synth_texts(log)[f"q:{uid}:reject"]
    assert "Red" in reject_text and "Blue" in reject_text
    assert "Green" not in reject_text  # a disabled option is never offered


def test_select_with_no_enabled_option_speaks_only_the_no_match_phrase() -> None:
    form = _select_form(enumerate_meta=None, options=[FieldOption(value="g", label="Green", disabled=True)])
    s, log = _session(form)
    log += _advance(s)
    out = _say(s, "color", "anything", log)
    rej = next(o for o in out if isinstance(o, AnswerRejected))
    assert rej.audio_keys == ["sys:no_match"]
    assert not any(k.endswith(":reject") for k in _synth_texts(log))


def test_spanish_boolean_rejection_uses_the_spanish_prompt() -> None:
    form = _real_form()
    s, log = _session(form, locale="es")
    log += _advance(s)
    _say(s, "field_10853", "María López", log)
    out = _say(s, "field_10854", "quizás", log)
    rej = next(o for o in out if isinstance(o, AnswerRejected))
    reject_text = _synth_texts(log)[rej.audio_keys[1]]
    assert reject_text == Narrator("es").render("boolean_prompt")


def test_reject_segment_is_never_read_as_part_of_the_question() -> None:
    form = _real_form()
    s, log = _session(form)
    log += _advance(s)
    q = next(o for o in log if isinstance(o, Question))
    _say(s, "field_10853", "Maria Lopez", log)
    q2 = [o for o in log if isinstance(o, Question)][-1]
    for question in (q, q2):
        assert not any(k.endswith(":reject") for k in question.narration.audio_keys)
        assert not any(k.endswith(":reject") for k in question.narration.segments)


# ---- 2. the review is read aloud: the prompt names the keys to play --------------------------
def test_review_prompt_lists_every_review_key_in_order_ending_with_the_close() -> None:
    form = _real_form()
    s, log = _session(form)
    log += _advance(s)
    for fid, text in (
        ("field_10853", "Maria Lopez"),
        ("field_10854", "yes"),
        ("field_10855", "yes"),
        ("field_10857", "yes"),
    ):
        _say(s, fid, text, log)
    prompt = [o for o in log if isinstance(o, ReviewPrompt)][-1]
    review_synth = [o for o in log if isinstance(o, Synthesize) and "review:intro" in o.texts][-1]
    assert prompt.audio_keys == review_synth.keys
    assert prompt.audio_keys[0] == "review:intro" and prompt.audio_keys[-1] == "review:close"
    assert prompt.to_wire()["audio_keys"] == prompt.audio_keys


# ---- 3. a spoken "No" opens the follow-up a legacy '0' rule guards ---------------------------
def test_real_form_no_answer_shows_the_zero_valued_follow_up() -> None:
    form = _real_form()
    s, log = _session(form)
    log += _advance(s)
    for fid, text in (
        ("field_10853", "Maria Lopez"),
        ("field_10854", "yes"),
        ("field_10855", "yes"),
        ("field_10857", "no"),
    ):
        _say(s, fid, text, log)
    assert s.state.answers["field_10857"].value is False
    asked = [o.field_id for o in log if isinstance(o, Question)]
    assert asked[-1] == "field_10858"


def _cond(value, operator=ConditionOperator.EQ) -> FieldCondition:
    return FieldCondition(field_id="flag", operator=operator, value=value)


def _flag_form() -> FormSchema:
    fields = [FormField(field_id="flag", field_type=FieldType.BOOLEAN, label="Flag", required=False)]
    return FormSchema(form_id="b", title="B", sections=[FormSection(section_id="s", title="S", fields=fields)])


@pytest.mark.parametrize(
    ("answer", "value", "op", "expected"),
    [
        (False, "0", ConditionOperator.EQ, True),
        (True, "1", ConditionOperator.EQ, True),
        (True, "0", ConditionOperator.EQ, False),
        (False, "no", ConditionOperator.EQ, True),
        (True, " Yes ", ConditionOperator.EQ, True),
        (False, "0", ConditionOperator.NEQ, False),
        (True, "0", ConditionOperator.NEQ, True),
        (False, ["0", "x"], ConditionOperator.IN, True),
        (True, ["0"], ConditionOperator.NOT_IN, True),
        (False, "maybe", ConditionOperator.EQ, False),  # not a yes/no word: no coercion
        ("0", "false", ConditionOperator.EQ, False),  # string vs string is unchanged
    ],
)
def test_boolean_answer_matches_yes_no_condition_values(answer, value, op, expected) -> None:
    form = _flag_form()
    cond = _cond(value, op)
    cond = cond.model_copy(update={"field_uid": form.sections[0].fields[0].field_uid})
    assert _eval_condition(cond, {"flag": answer}, form) is expected
