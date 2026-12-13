"""NAV-10726 — a voice form must work by ear: rejection, options and review are spoken.

Fixture: ``tests/fixtures/legacy_yes_no_follow_ups.json`` keeps the exact structure of a real adopted
legacy form (field types, ``required`` flags and rules); every title, label, id and the tenant are
neutral placeholders. Its yes/no follow-ups are ``depends_on`` rules that compare a boolean answer
with ``"0"``.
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
    ConfirmAnswer,
    FormComplete,
    PlanReady,
    Question,
    ReviewPrompt,
    ReviewStart,
    StartSession,
    SubmitDone,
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
from tests.formdesigner.audio_ws_harness import (
    _Env,
    _fill,
    _voice_form,
    connect,
    FakeLLM,
    jsons,
    say,
    start,
    until,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "legacy_yes_no_follow_ups.json"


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
    _say(s, "field_01", "Maria Lopez", log)
    out = _say(s, "field_02", "maybe", log)
    rej = next(o for o in out if isinstance(o, AnswerRejected))
    uid = _by_uid(form, "field_02")
    assert rej.code == "NO_MATCH"
    # A yes/no question reuses its own "Please answer yes or no." segment: no new synthesis.
    assert rej.audio_keys == ["sys:no_match", f"q:{uid}:options"]
    assert not any(isinstance(o, Synthesize) for o in out)
    texts = _synth_texts(log)  # everything synthesised before the rejection
    assert texts["sys:no_match"] and texts[f"q:{uid}:options"] == "Please answer yes or no."
    assert rej.error.endswith("Please answer yes or no.")
    wire = rej.to_wire()
    assert wire["audio_keys"] == rej.audio_keys and wire["type"] == "answer_rejected"


def _select_form(*, enumerate_meta: str | None, options: list[FieldOption]) -> FormSchema:
    meta = {"voice": {"enumerate": enumerate_meta}} if enumerate_meta else None
    fields = [
        FormField(
            field_id="color", field_type=FieldType.SELECT, label="Color", required=True, options=options, meta=meta
        ),
        FormField(field_id="note", field_type=FieldType.TEXT, label="Note", required=False),
    ]
    return FormSchema(form_id="f", title="F", sections=[FormSection(section_id="s1", title="S", fields=fields)])


_RGB = [
    FieldOption(value="r", label="Red"),
    FieldOption(value="g", label="Green", disabled=True),
    FieldOption(value="b", label="Blue"),
]


def _reject(
    form: FormSchema, text: str = "purple elephant", *, cfg: VoiceFormConfig | None = None
) -> tuple[AudioFormSession, list, list, AnswerRejected]:
    s, log = _session(form, cfg=cfg)
    log += _advance(s)
    out = _say(s, "color", text, log)
    return s, log, out, next(o for o in out if isinstance(o, AnswerRejected))


@pytest.mark.parametrize("enumerate_meta", [None, "always"])
def test_select_no_match_rejection_names_the_enabled_labels(enumerate_meta: str | None) -> None:
    form = _select_form(enumerate_meta=enumerate_meta, options=_RGB)
    _, log, out, rej = _reject(form)
    key = f"q:{_by_uid(form, 'color')}:reject"
    assert rej.audio_keys == ["sys:no_match", key]
    synth = next(o for o in out if isinstance(o, Synthesize) and key in o.texts)
    assert out.index(synth) < out.index(rej)  # the options audio goes out BEFORE the rejection
    assert synth.texts[key] == "The options are: Red, Blue."  # a disabled option is never offered


def test_a_second_rejection_reuses_the_options_segment() -> None:
    form = _select_form(enumerate_meta=None, options=_RGB)
    s, log, _, rej = _reject(form)
    again = _say(s, "color", "pink", log)
    assert next(o for o in again if isinstance(o, AnswerRejected)).audio_keys == rej.audio_keys
    assert not any(isinstance(o, Synthesize) for o in again)


def test_changed_options_are_synthesised_again() -> None:
    form = _select_form(enumerate_meta=None, options=_RGB)
    s, log, _, rej = _reject(form)
    s._questions["color"].options = [{"value": "y", "label": "Yellow"}]  # e.g. a dynamic select refreshed
    again = _say(s, "color", "pink", log)
    synth = [o for o in again if isinstance(o, Synthesize)]
    assert synth and synth[0].texts[rej.audio_keys[1]] == "The options are: Yellow."


def test_count_only_rejection_reuses_the_question_options_segment() -> None:
    form = _select_form(enumerate_meta="count_only", options=_RGB)
    _, log, out, rej = _reject(form)
    key = f"q:{_by_uid(form, 'color')}:options"  # the question already says "There are 2 options on screen."
    assert rej.audio_keys == ["sys:no_match", key]
    assert _synth_texts(log)[key] == Narrator("en").render("options_count_only", count=2)
    assert not any(isinstance(o, Synthesize) for o in out)


_STORES = [FieldOption(value=f"s{i}", label=f"Store {i}") for i in range(40)]


def test_long_list_read_item_by_item_gets_its_own_count_segment() -> None:
    form = _select_form(enumerate_meta=None, options=_STORES)  # enumerate_options=True: items are read one by one
    _, _, out, rej = _reject(form)
    key = f"q:{_by_uid(form, 'color')}:reject"
    assert rej.audio_keys == ["sys:no_match", key]
    text = next(o for o in out if isinstance(o, Synthesize)).texts[key]
    assert text == Narrator("en").render("options_count_only", count=40) and "Store" not in text


def test_long_list_with_a_count_question_reuses_the_question_options_segment() -> None:
    form = _select_form(enumerate_meta=None, options=_STORES)
    _, log, out, rej = _reject(form, cfg=VoiceFormConfig(max_questions=None, enumerate_options=False))
    key = f"q:{_by_uid(form, 'color')}:options"
    assert rej.audio_keys == ["sys:no_match", key]
    assert _synth_texts(log)[key] == Narrator("en").render("options_count_only", count=40)
    assert not any(isinstance(o, Synthesize) for o in out)


def test_count_rejection_never_reuses_question_audio_that_says_another_count() -> None:
    form = _select_form(enumerate_meta="count_only", options=_RGB)
    s, log, _, first = _reject(form)
    s._questions["color"].options = [{"value": "y", "label": "Yellow"}]  # e.g. a dynamic select refreshed
    again = _say(s, "color", "pink", log)
    rej = next(o for o in again if isinstance(o, AnswerRejected))
    key = f"q:{_by_uid(form, 'color')}:reject"  # the question audio still says "2 options"
    assert first.audio_keys[1].endswith(":options") and rej.audio_keys == ["sys:no_match", key]
    synth = next(o for o in again if isinstance(o, Synthesize))
    assert synth.texts[key] == Narrator("en").render("options_count_only", count=1)
    assert again.index(synth) < again.index(rej)


def test_enumerate_never_speaks_only_the_no_match_phrase() -> None:
    _, _, out, rej = _reject(_select_form(enumerate_meta="never", options=_RGB))
    assert rej.audio_keys == ["sys:no_match"]
    assert not any(isinstance(o, Synthesize) for o in out)


def test_select_with_no_enabled_option_speaks_only_the_no_match_phrase() -> None:
    form = _select_form(enumerate_meta=None, options=[FieldOption(value="g", label="Green", disabled=True)])
    _, log, _, rej = _reject(form, "anything")
    assert rej.audio_keys == ["sys:no_match"]
    assert not any(k.endswith(":reject") for k in _synth_texts(log))


def test_spanish_boolean_rejection_uses_the_spanish_prompt() -> None:
    form = _real_form()
    s, log = _session(form, locale="es")
    log += _advance(s)
    _say(s, "field_01", "María López", log)
    out = _say(s, "field_02", "quizás", log)
    rej = next(o for o in out if isinstance(o, AnswerRejected))
    assert _synth_texts(log)[rej.audio_keys[1]] == Narrator("es").render("boolean_prompt")


def test_reject_segment_is_never_read_as_part_of_the_question() -> None:
    form = _real_form()
    s, log = _session(form)
    log += _advance(s)
    q = next(o for o in log if isinstance(o, Question))
    _say(s, "field_01", "Maria Lopez", log)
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
        ("field_01", "Maria Lopez"),
        ("field_02", "yes"),
        ("field_03", "yes"),
        ("field_05", "yes"),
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
        ("field_01", "Maria Lopez"),
        ("field_02", "yes"),
        ("field_03", "yes"),
        ("field_05", "no"),
    ):
        _say(s, fid, text, log)
    assert s.state.answers["field_05"].value is False
    asked = [o.field_id for o in log if isinstance(o, Question)]
    assert asked[-1] == "field_06"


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
        ([True], "1", ConditionOperator.CONTAINS, True),  # mirrors condition-engine.ts holds()
        (False, "no", ConditionOperator.CONTAINS, True),
        ([True], "0", ConditionOperator.NOT_CONTAINS, True),
    ],
)
def test_boolean_answer_matches_yes_no_condition_values(answer, value, op, expected) -> None:
    form = _flag_form()
    cond = _cond(value, op)
    cond = cond.model_copy(update={"field_uid": form.sections[0].fields[0].field_uid})
    assert _eval_condition(cond, {"flag": answer}, form) is expected


# ---- 4. over the real WS adapter (aiohttp, in-order outbound loop) -----------------------------
class TestRejectionAndReviewOverTheSocket:
    async def test_v2_choice_rejection_audio_arrives_before_the_frame(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        frames = await start(ws, env)
        assert "sys:no_match" in {m["key"] for m in jsons(frames, "audio_segment")}
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")  # "color"
        fr = await say(ws, env, "purple elephant", 0.95, "answer_rejected", "error")
        rej = fr[-1]
        assert rej["type"] == "answer_rejected" and rej["code"] == "NO_MATCH"
        assert rej["audio_keys"][0] == "sys:no_match" and rej["audio_keys"][1].endswith(":reject")
        header_at = next(i for i, m in enumerate(fr) if isinstance(m, dict) and m.get("key") == rej["audio_keys"][1])
        assert isinstance(fr[header_at + 1], bytes) and header_at < len(fr) - 1
        assert fr[header_at]["text"] == "The options are: Red, Green, Blue."
        await ws.close()

    async def test_v1_rejection_never_names_audio_keys(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        await ws.send_json({"type": "start_session", "form_uid": str(env.form.form_uid)})
        await until(ws, "question", "error")
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        fr = await say(ws, env, "purple elephant", 0.95, "answer_rejected", "error")
        assert fr[-1]["type"] == "answer_rejected" and "audio_keys" not in fr[-1]
        await ws.close()

    async def test_v1_rejection_error_text_is_unchanged(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        await ws.send_json({"type": "start_session", "form_uid": str(env.form.form_uid)})
        await until(ws, "question", "error")
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        fr = await say(ws, env, "purple elephant", 0.95, "answer_rejected", "error")
        rej = fr[-1]
        # A v1 client gets exactly the pre-NAV-10726 text: the no_match phrase, no spoken options.
        assert rej == {
            "type": "answer_rejected",
            "field_id": "color",
            "error": Narrator("en").render("no_match"),
            "code": "NO_MATCH",
        }
        await ws.close()

    async def test_v2_rejection_error_text_says_the_options(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        await start(ws, env)
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        rej = (await say(ws, env, "purple elephant", 0.95, "answer_rejected", "error"))[-1]
        assert rej["error"] == f'{Narrator("en").render("no_match")} The options are: Red, Green, Blue.'
        assert "v1_error" not in rej  # the v1 text is adapter-only, never a v2 wire key
        await ws.close()

    async def test_every_review_key_is_announced_before_the_review_prompt(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        frames = await start(ws, env)
        frames += await _fill(ws, env)
        frames += await until(ws, "review_prompt")
        prompt = frames[-1]
        announced = [m["key"] for m in jsons(frames, "audio_segment")]
        assert prompt["audio_keys"][0] == "review:intro" and prompt["audio_keys"][-1] == "review:close"
        assert set(prompt["audio_keys"]) <= set(announced)
        await ws.close()

    async def test_v2_review_re_prompt_names_a_key_announced_at_start(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        frames = await start(ws, env)
        frames += await _fill(ws, env)
        frames += await until(ws, "review_prompt")
        fr = await say(ws, env, "purple elephant", 0.95, "review_prompt", "error")
        assert fr[-1]["type"] == "review_prompt" and fr[-1]["audio_keys"] == ["sys:review_all_correct"]
        assert "sys:review_all_correct" in {m["key"] for m in jsons(frames, "audio_segment")}
        await ws.close()


# ---- 5. "change 4" in the review, and the spoken success line ----------------------------------


def _to_review(form: FormSchema) -> tuple[AudioFormSession, list]:
    s, log = _session(form)
    log += _advance(s)
    for fid, text in (
        ("field_01", "Maria Lopez"),
        ("field_02", "yes"),
        ("field_03", "yes"),
        ("field_05", "yes"),
    ):
        _say(s, fid, text, log)
    return s, log


def test_change_four_in_the_review_re_asks_q4_then_the_follow_up_then_reviews_again() -> None:
    form = _real_form()
    s, log = _to_review(form)
    out = _say(s, "_review", "Change four.", log)
    assert [o.field_id for o in out if isinstance(o, Question)] == ["field_05"]
    _say(s, "field_05", "no", log)  # the "0" rule now shows the follow-up
    assert [o.field_id for o in log if isinstance(o, Question)][-1] == "field_06"
    _say(s, "field_06", "The card reader won't read cards.", log)
    review = [o for o in log if isinstance(o, ReviewStart)][-1]
    assert [it.field_id for it in review.items][-2:] == ["field_05", "field_06"]
    assert next(it for it in review.items if it.field_id == "field_05").answer_text == "no"


def test_form_complete_names_the_spoken_success_line() -> None:
    form = _real_form()
    s, log = _session(form)
    log += _advance(s)  # sys:* phrases are synthesised with the first plan
    assert _synth_texts(log)["sys:submitted"] == "Your form has been submitted successfully."
    out = s.handle(SubmitDone(type="_submit_done", outcome={"submission_id": "sub-1"}))
    done = next(o for o in out if isinstance(o, FormComplete))
    assert done.audio_keys == ["sys:submitted"]
    assert done.to_wire()["audio_keys"] == ["sys:submitted"]


def test_spanish_success_line() -> None:
    assert Narrator("es").render("submitted") == "Tu formulario se envió correctamente."


class TestSuccessLineOverTheSocket:
    async def test_v2_form_complete_names_sys_submitted_and_its_audio_came_first(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        frames = await start(ws, env)
        assert "sys:submitted" in {m["key"] for m in jsons(frames, "audio_segment")}
        await _fill(ws, env)
        await until(ws, "review_prompt")
        await ws.send_json({"type": "review_confirm", "confirmed": True})
        done = (await until(ws, "form_complete", "error", "validation_errors"))[-1]
        assert done["type"] == "form_complete" and done["audio_keys"] == ["sys:submitted"]
        await ws.close()

    async def test_v1_form_complete_never_names_audio_keys(self, aiohttp_client) -> None:
        env = _Env(_voice_form(), FakeLLM())
        ws = await connect(await aiohttp_client(env.app), env)
        await ws.send_json({"type": "start_session", "form_uid": str(env.form.form_uid)})
        await until(ws, "question", "error")
        for value, field in (("Ann", "name"), ("red", "color"), ("yes", "agree"), ("hunter2", "secret")):
            await ws.send_json({"type": "answer_text", "field_id": field, "value": value})
            fr = await until(ws, "question", "form_complete", "error", "validation_errors")
            if fr[-1]["type"] != "question":
                break
        while fr[-1]["type"] == "question":  # the optional dependent "comment"
            await ws.send_json({"type": "skip_question", "field_id": fr[-1]["field_id"]})
            fr = await until(ws, "question", "form_complete", "error", "validation_errors")
        assert fr[-1]["type"] == "form_complete" and "audio_keys" not in fr[-1]
        await ws.close()


# ---- 6. every re-prompt in the review is spoken, not only the first one ------------------------
def _review_reprompt(s: AudioFormSession, log: list, how: str) -> list:
    if how == "unrecognised reply":  # not a confirm phrase, not an item, not a command
        return _say(s, "_review", "purple elephant", log)
    if how == "command":  # a command that is not send / yes / stop (here: help)
        return _say(s, "_review", "help", log)
    _say(s, "_review", "stop", log)  # a declined stop goes back to the review
    return list(s.handle(ConfirmAnswer(type="confirm_answer", field_id="", confirmed=False)))


@pytest.mark.parametrize("how", ["unrecognised reply", "command", "declined stop"])
def test_review_re_prompt_names_the_spoken_closing_line(how: str) -> None:
    s, log = _to_review(_real_form())
    assert _synth_texts(log)["sys:review_all_correct"]  # synthesised at start_session
    out = _review_reprompt(s, log, how)
    prompt = next(o for o in out if isinstance(o, ReviewPrompt))
    assert prompt.audio_keys == ["sys:review_all_correct"]
    assert prompt.to_wire()["audio_keys"] == ["sys:review_all_correct"]
    assert prompt.text == Narrator("en").render("review_all_correct")
