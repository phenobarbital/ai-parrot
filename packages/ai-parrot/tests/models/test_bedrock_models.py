"""Unit tests for the Nova / multi-provider extensions to
``parrot.clients.amazon.models`` (FEAT-302, TASK-1744).

Complements the existing Claude-focused suite at
``packages/ai-parrot/tests/test_bedrock_models.py`` (TASK-1514) with
coverage for Amazon Nova model IDs and the ``amazon.`` pass-through prefix.

Also covers Module 1 of FEAT-405 (TASK-2083): the 2026-generation model-ID
translation — ``au.``/``global.`` prefixes, ``minimax.``/``zai.``/
``moonshotai.`` vendor-namespace pass-through, the suffix-less Claude Opus 5
/ Fable 5 map entries, and the ``REQUIRES_REGION_PREFIX`` allowlist
inversion that keeps ``region_prefix`` from leaking onto prefix-less vendor
models (the day-one bug, [R6]).
"""

import pytest
from parrot.clients.amazon.models import (
    AmazonModel,
    PUBLIC_TO_BEDROCK,
    REGION_PREFIX_ENV,
    REGION_PREFIX_PROFILES,
    REQUIRES_REGION_PREFIX,
    RETIRED_MODELS,
    RetiredModelError,
    _is_bedrock_id,
    _parse_prefix_override,
    translate,
)


@pytest.fixture(autouse=True)
def _no_region_prefix_override(monkeypatch):
    """Pin the table defaults: navconfig may export BEDROCK_REGION_PREFIX from env/.env."""
    monkeypatch.delenv(REGION_PREFIX_ENV, raising=False)


class TestBedrockModelTranslateNova:
    def test_nova_2_sonic(self):
        assert translate("nova-2-sonic") == "amazon.nova-2-sonic-v1:0"

    def test_nova_2_sonic_with_region(self):
        assert translate("nova-2-sonic", region_prefix="us") == "us.amazon.nova-2-sonic-v1:0"

    def test_passthrough_amazon_id(self):
        assert translate("amazon.nova-2-sonic-v1:0") == "amazon.nova-2-sonic-v1:0"

    def test_is_bedrock_id_amazon(self):
        assert _is_bedrock_id("amazon.nova-2-sonic-v1:0") is True

    def test_nova_pro(self):
        assert translate("nova-pro") == "amazon.nova-pro-v1:0"

    def test_nova_lite(self):
        assert translate("nova-lite") == "amazon.nova-lite-v1:0"

    def test_nova_micro(self):
        assert translate("nova-micro") == "amazon.nova-micro-v1:0"


_RETIRED = sorted(RETIRED_MODELS)


class TestRetiredModels:
    """Models AWS answered "reached the end of its life" for on 2026-12-07."""

    def test_registry_holds_the_seven_retired_models(self):
        assert set(RETIRED_MODELS) == {
            "claude-sonnet-4-20250514",
            "claude-3-7-sonnet-20250219",
            "claude-3-5-haiku-20241022",
            "nova-sonic",
            "nova-premier",
            "nova-canvas",
            "nova-reel",
        }

    @pytest.mark.parametrize("public_id", _RETIRED)
    def test_not_offered_as_active(self, public_id):
        assert public_id not in PUBLIC_TO_BEDROCK
        assert public_id not in {m.value for m in AmazonModel}
        assert public_id not in REQUIRES_REGION_PREFIX

    @pytest.mark.parametrize("public_id", _RETIRED)
    def test_public_id_raises(self, public_id):
        with pytest.raises(RetiredModelError, match="reached end of life"):
            translate(public_id)

    @pytest.mark.parametrize("public_id", _RETIRED)
    def test_public_id_with_region_prefix_raises(self, public_id):
        with pytest.raises(RetiredModelError):
            translate(public_id, region_prefix="us")

    @pytest.mark.parametrize("public_id", _RETIRED)
    def test_bedrock_id_raises(self, public_id):
        with pytest.raises(RetiredModelError):
            translate(RETIRED_MODELS[public_id].bedrock_id)

    @pytest.mark.parametrize("prefix", ["us.", "global."])
    def test_region_prefixed_bedrock_id_raises(self, prefix):
        with pytest.raises(RetiredModelError):
            translate(f"{prefix}amazon.nova-premier-v1:0")

    def test_arn_raises(self):
        arn = "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-canvas-v1:0"
        with pytest.raises(RetiredModelError):
            translate(arn)

    def test_message_names_the_eol_date(self):
        with pytest.raises(RetiredModelError, match="on 2026-09-30"):
            translate("nova-canvas")

    def test_message_without_a_published_date(self):
        with pytest.raises(RetiredModelError) as exc:
            translate("claude-3-5-haiku-20241022")
        assert "reached end of life and AWS no longer serves it" in str(exc.value)

    def test_is_a_value_error(self):
        assert issubclass(RetiredModelError, ValueError)

    def test_active_neighbours_still_translate(self):
        assert translate("nova-2-sonic") == "amazon.nova-2-sonic-v1:0"
        assert translate("nova-pro") == "amazon.nova-pro-v1:0"


class TestPrefixPolicy:
    """FEAT-405 [R6]: REQUIRES_REGION_PREFIX is an ALLOWLIST inversion."""

    def test_unmapped_model_never_prefixed(self):
        """THE day-one bug: region_prefix must not leak onto MiniMax."""
        assert translate("minimax.minimax-m2.5", region_prefix="us") == "minimax.minimax-m2.5"

    @pytest.mark.parametrize("model_id", ["moonshotai.kimi-k2.5", "zai.glm-5"])
    def test_other_prefixless_models(self, model_id):
        assert translate(model_id, region_prefix="us") == model_id

    def test_mapped_model_uses_caller_prefix(self):
        assert translate("claude-opus-5", region_prefix="eu").startswith("eu.")

    def test_mapped_model_falls_back_to_map_default(self):
        assert "claude-opus-5" in REQUIRES_REGION_PREFIX
        assert translate("claude-opus-5").startswith(f"{REQUIRES_REGION_PREFIX['claude-opus-5']}.")

    def test_explicit_prefix_on_unmapped_model_warns(self, caplog):
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            result = translate("minimax.minimax-m2.5", region_prefix="us")
        assert result == "minimax.minimax-m2.5"
        assert any("prefix" in r.message.lower() for r in caplog.records)

    @pytest.mark.parametrize(
        "already_prefixed_id",
        [
            # The two no-tools Nova seats' current default (FEAT-405 follow-up:
            # migrated off us.anthropic.* — those need a per-account Bedrock
            # Anthropic use-case form; native Nova ids do not).
            "us.amazon.nova-2-lite-v1:0",
            "global.anthropic.claude-opus-5",
            "us.anthropic.claude-haiku-4-5-20251001-v1:0",
            "global.anthropic.claude-fable-5",
        ],
    )
    def test_explicit_prefix_on_already_prefixed_id_does_not_warn(self, already_prefixed_id, caplog):
        """Code-review fix: a model's OWN verified default id (already
        region-prefixed, e.g. NovaAdversarialReviewProfile/
        NovaMechanicalProfile's defaults) must not spam a false-positive
        'ignoring the prefix' warning just because a caller (e.g.
        NovaClient's own region_prefix="us" default) also happens to pass
        region_prefix="us" redundantly — the id is already fully resolved."""
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            result = translate(already_prefixed_id, region_prefix="us")
        assert result == already_prefixed_id
        assert not [r for r in caplog.records if r.levelname == "WARNING"]


class TestPassThrough:
    """Recognised region prefixes and vendor namespaces."""

    @pytest.mark.parametrize("prefix", ["us.", "eu.", "apac.", "au.", "jp.", "global."])
    def test_known_prefixes_pass_through(self, prefix):
        already = f"{prefix}anthropic.claude-opus-5"
        assert translate(already) == already

    @pytest.mark.parametrize(
        "model_id",
        [
            "minimax.minimax-m2.5",
            "zai.glm-5",
            "moonshotai.kimi-k2.5",
        ],
    )
    def test_vendor_namespaces_no_warning(self, model_id, caplog):
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            assert translate(model_id) == model_id
        assert not [r for r in caplog.records if r.levelname == "WARNING"]


class TestAmazonErgo:
    """Amazon Ergo 1.0 — inference-profile only, default us prefix (FEAT-964)."""

    def test_ergo_public_id_translates_to_us_profile(self):
        assert translate("ergo-1.0") == "us.amazon.ergo-1.0"
        assert translate("ergo-1.0", region_prefix="global") == "global.amazon.ergo-1.0"
        assert AmazonModel.ERGO_1_0.value == "ergo-1.0"
        assert PUBLIC_TO_BEDROCK["ergo-1.0"] == "amazon.ergo-1.0"
        assert REQUIRES_REGION_PREFIX["ergo-1.0"] == "us"

    def test_ergo_prefixed_ids_pass_through(self):
        assert translate("global.amazon.ergo-1.0") == "global.amazon.ergo-1.0"
        assert translate("us.amazon.ergo-1.0") == "us.amazon.ergo-1.0"

    def test_ergo_bare_base_id_gets_default_prefix(self):
        # The base id is not invocable in-region; the repair path adds the default prefix.
        assert translate("amazon.ergo-1.0") == "us.amazon.ergo-1.0"


# Anthropic's Bedrock "API model IDs" table, read 2026-12-07
# (https://platform.claude.com/docs/en/build-with-claude/claude-on-amazon-bedrock-legacy).
DOCUMENTED_CLAUDE_BASE_IDS = {
    "claude-opus-5-5": "anthropic.claude-opus-5-5",
    "claude-opus-5": "anthropic.claude-opus-5",
    "claude-sonnet-5-5": "anthropic.claude-sonnet-5-5",
    "claude-sonnet-5": "anthropic.claude-sonnet-5",
    "claude-haiku-5-5": "anthropic.claude-haiku-5-5",
    "claude-fable-5": "anthropic.claude-fable-5",
    "claude-fable-5-1": "anthropic.claude-fable-5-1",
    "claude-fable-5-2": "anthropic.claude-fable-5-2",
    "claude-opus-4-8": "anthropic.claude-opus-4-8",
    "claude-opus-4-7": "anthropic.claude-opus-4-7",
    "claude-opus-4-6": "anthropic.claude-opus-4-6-v1",
    "claude-sonnet-4-6": "anthropic.claude-sonnet-4-6",
    "claude-opus-4-5": "anthropic.claude-opus-4-5-20251101-v1:0",
    "claude-sonnet-4-5": "anthropic.claude-sonnet-4-5-20250929-v1:0",
    "claude-haiku-4-5": "anthropic.claude-haiku-4-5-20251001-v1:0",
    "claude-opus-4-1": "anthropic.claude-opus-4-1-20250805-v1:0",
}


class TestClaudeBedrockTable:
    """Claude rows match Anthropic's Bedrock model table (issue:5c0fef9e18b8)."""

    @pytest.mark.parametrize(("public_id", "base_id"), sorted(DOCUMENTED_CLAUDE_BASE_IDS.items()))
    def test_documented_base_id(self, public_id, base_id):
        assert PUBLIC_TO_BEDROCK[public_id] == base_id

    @pytest.mark.parametrize("public_id", sorted(DOCUMENTED_CLAUDE_BASE_IDS))
    def test_documented_claude_model_defaults_to_us_profile(self, public_id):
        assert REQUIRES_REGION_PREFIX[public_id] == "us"
        assert translate(public_id) == f"us.{DOCUMENTED_CLAUDE_BASE_IDS[public_id]}"

    def test_no_speculative_dated_4_6_ids(self):
        assert not [bid for bid in PUBLIC_TO_BEDROCK.values() if "20260115" in bid]

    def test_dated_alias_gets_the_alias_default(self):
        assert translate("claude-sonnet-4-5-20250929") == "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
        assert translate("claude-opus-4-1-20250805") == "us.anthropic.claude-opus-4-1-20250805-v1:0"

    @pytest.mark.parametrize(
        ("member", "public_id"),
        [
            ("CLAUDE_OPUS_5_5", "claude-opus-5-5"),
            ("CLAUDE_SONNET_5_5", "claude-sonnet-5-5"),
            ("CLAUDE_HAIKU_5_5", "claude-haiku-5-5"),
            ("CLAUDE_OPUS_4_8", "claude-opus-4-8"),
            ("CLAUDE_OPUS_4_7", "claude-opus-4-7"),
        ],
    )
    def test_amazon_model_members(self, member, public_id):
        assert AmazonModel[member].value == public_id
        assert public_id in PUBLIC_TO_BEDROCK

    def test_profiles_cover_the_allowlist(self):
        assert set(REGION_PREFIX_PROFILES) == set(REQUIRES_REGION_PREFIX)
        for public_id, default in REQUIRES_REGION_PREFIX.items():
            assert default in REGION_PREFIX_PROFILES[public_id], public_id

    def test_jp_prefixed_id_is_already_resolved(self, caplog):
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            assert translate("jp.anthropic.claude-opus-4-8", region_prefix="us") == "jp.anthropic.claude-opus-4-8"
        assert not [r for r in caplog.records if r.levelname == "WARNING"]


class TestRegionPrefixOverride:
    """BEDROCK_REGION_PREFIX replaces the default prefix where the model publishes it."""

    def test_global_override_switches_models_with_a_global_profile(self, monkeypatch):
        monkeypatch.setenv(REGION_PREFIX_ENV, "global")
        assert translate("claude-opus-5") == "global.anthropic.claude-opus-5"
        assert translate("claude-opus-5-5") == "global.anthropic.claude-opus-5-5"
        assert translate("ergo-1.0") == "global.amazon.ergo-1.0"
        assert translate("anthropic.claude-fable-5") == "global.anthropic.claude-fable-5"

    def test_override_skips_models_without_that_profile(self, monkeypatch):
        monkeypatch.setenv(REGION_PREFIX_ENV, "global")
        assert translate("claude-opus-4-1") == "us.anthropic.claude-opus-4-1-20250805-v1:0"
        assert translate("llama4-maverick-17b-instruct") == "us.meta.llama4-maverick-17b-instruct-v1:0"
        monkeypatch.setenv(REGION_PREFIX_ENV, "jp")
        assert translate("claude-opus-5") == "us.anthropic.claude-opus-5"
        assert translate("claude-opus-5-5") == "jp.anthropic.claude-opus-5-5"

    def test_override_value_is_normalised(self, monkeypatch):
        monkeypatch.setenv(REGION_PREFIX_ENV, " EU. ")
        assert translate("claude-sonnet-4-6") == "eu.anthropic.claude-sonnet-4-6"

    def test_explicit_region_prefix_beats_the_override(self, monkeypatch):
        monkeypatch.setenv(REGION_PREFIX_ENV, "global")
        assert translate("claude-opus-5", region_prefix="us") == "us.anthropic.claude-opus-5"

    def test_override_never_prefixes_models_outside_the_allowlist(self, monkeypatch):
        monkeypatch.setenv(REGION_PREFIX_ENV, "global")
        assert translate("glm-5") == "zai.glm-5"
        assert translate("nova-pro") == "amazon.nova-pro-v1:0"
        assert translate("nova-2-lite") == "amazon.nova-2-lite-v1:0"

    def test_unknown_override_is_ignored_with_a_warning(self, monkeypatch, caplog):
        monkeypatch.setenv(REGION_PREFIX_ENV, "mars-test")
        _parse_prefix_override.cache_clear()  # the warning is logged once per distinct value
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            assert translate("claude-opus-5") == "us.anthropic.claude-opus-5"
        assert any(REGION_PREFIX_ENV in r.getMessage() for r in caplog.records)


class TestNewMapEntries:
    """Claude Opus 5 / Fable 5 — 2026 generation, no ``-vN:0`` suffix."""

    def test_opus5_bedrock_id_has_no_version_suffix(self):
        assert PUBLIC_TO_BEDROCK["claude-opus-5"] == "anthropic.claude-opus-5"

    def test_fable5_bedrock_id_has_no_version_suffix(self):
        assert PUBLIC_TO_BEDROCK["claude-fable-5"] == "anthropic.claude-fable-5"

    def test_opus5_default_prefix_applied(self):
        # No explicit region_prefix -> REQUIRES_REGION_PREFIX default kicks
        # in ("us": Opus 5 publishes us./eu./au./global. profiles, and the
        # project key is denied global.*), and the suffix-less base id is kept.
        assert translate("claude-opus-5") == "us.anthropic.claude-opus-5"

    def test_fable5_default_prefix_applied(self):
        assert translate("claude-fable-5") == "us.anthropic.claude-fable-5"
        assert "-v1:0" not in translate("claude-fable-5")

    def test_bedrock_translate_fable_5_2(self) -> None:
        """Fable 5.2 publishes global. and us.; the default is us."""
        assert translate("claude-fable-5-2") == "us.anthropic.claude-fable-5-2"
        assert translate("claude-fable-5-2", region_prefix="global") == "global.anthropic.claude-fable-5-2"
        assert REQUIRES_REGION_PREFIX["claude-fable-5-2"] == "us"
        assert PUBLIC_TO_BEDROCK["claude-fable-5-2"] == "anthropic.claude-fable-5-2"
        assert AmazonModel.CLAUDE_FABLE_5_2.value == "claude-fable-5-2"

    def test_unknown_id_warns_and_passes_through(self, caplog):
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            assert translate("totally-made-up-model") == "totally-made-up-model"
        assert any(r.levelname == "WARNING" for r in caplog.records)


class TestUnprefixedIdRepair:
    """A Bedrock-shaped ID that is not usable as written must be repaired.

    Both spellings below were rejected by the Converse API with
    ``ValidationException: The provided model identifier is invalid`` when the
    pass-through branch returned them verbatim — the failure that broke the
    ``bedrock-converse`` sample agents.
    """

    def test_namespaced_public_id_is_resolved(self):
        """``anthropic.<public-id>`` gains its version suffix AND prefix."""
        assert translate("anthropic.claude-haiku-4-5") == "us.anthropic.claude-haiku-4-5-20251001-v1:0"

    def test_namespaced_public_id_honours_explicit_prefix(self):
        assert (
            translate("anthropic.claude-haiku-4-5", region_prefix="eu") == "eu.anthropic.claude-haiku-4-5-20251001-v1:0"
        )

    def test_bare_base_id_gains_required_prefix(self):
        """A base ID whose model has no in-region access gets its prefix."""
        assert translate("anthropic.claude-opus-5") == "us.anthropic.claude-opus-5"
        assert translate("anthropic.claude-fable-5") == "us.anthropic.claude-fable-5"
        assert translate("anthropic.claude-sonnet-4-5-20250929-v1:0") == "us.anthropic.claude-sonnet-4-5-20250929-v1:0"

    def test_complete_base_id_still_passes_through(self):
        """A prefix-free base ID of a model outside the allowlist must NOT be rewritten.

        Every Claude model still served on Bedrock is on the allowlist, so the example is Nova Pro
        (the previous one, Claude Sonnet 4, reached end of life on 2026-10-14).
        """
        bid = "amazon.nova-pro-v1:0"
        assert "nova-pro" not in REQUIRES_REGION_PREFIX
        assert translate(bid) == bid

    def test_already_prefixed_id_untouched(self):
        for bid in (
            "global.anthropic.claude-opus-5",
            "us.anthropic.claude-haiku-4-5-20251001-v1:0",
            "global.anthropic.claude-fable-5",
        ):
            assert translate(bid) == bid

    def test_vendor_namespace_never_repaired(self):
        for bid in ("minimax.minimax-m2.5", "zai.glm-5", "moonshotai.kimi-k2.5"):
            assert translate(bid) == bid

    def test_amazon_namespaced_public_id_is_resolved(self):
        assert translate("amazon.nova-2-lite") == "amazon.nova-2-lite-v1:0"

    def test_arn_never_repaired(self):
        arn = "arn:aws:bedrock:us-east-1::inference-profile/us.anthropic.claude-x"
        assert translate(arn) == arn

    def test_no_version_suffix_is_ever_guessed(self, caplog):
        """An unknown model is passed through, never string-munged."""
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            assert translate("anthropic.claude-not-a-real-model") == "anthropic.claude-not-a-real-model"


class TestThirdPartyBedrockModels:
    """Qwen3 Coder / GLM 5 / Kimi K2.5 / Llama 4 Maverick map entries.

    Each has a different prefixing rule, and the two Bedrock endpoints do not
    always agree on the ID — the sample agents in ``examples/agents/aws/``
    depend on the first three resolving correctly. Llama 4 Maverick is
    map-only (no sample ships: Meta geo-restricts it by caller location).
    """

    def test_llama4_maverick_is_geo_only(self):
        """No in-region access exists — the ``us.`` profile is mandatory."""
        assert REQUIRES_REGION_PREFIX["llama4-maverick-17b-instruct"] == "us"
        assert translate("llama4-maverick-17b-instruct") == "us.meta.llama4-maverick-17b-instruct-v1:0"

    @pytest.mark.parametrize(
        "spelling",
        [
            "meta.llama4-maverick-17b-instruct",
            "meta.llama4-maverick-17b-instruct-v1:0",
        ],
    )
    def test_llama4_namespaced_spellings_gain_the_prefix(self, spelling):
        """``meta.`` is prefixable, so a bare id must be repaired, not passed."""
        assert translate(spelling) == "us.meta.llama4-maverick-17b-instruct-v1:0"

    def test_llama4_already_prefixed_id_untouched(self):
        bid = "us.meta.llama4-maverick-17b-instruct-v1:0"
        assert translate(bid) == bid

    def test_qwen3_coder_runtime_id(self):
        """The public id maps to the bedrock-runtime (Converse) id."""
        assert translate("qwen3-coder-480b-a35b") == "qwen.qwen3-coder-480b-a35b-v1:0"

    def test_qwen3_coder_is_never_prefixed(self):
        """In-region only — no geo/global profile, so no prefix is added."""
        assert "qwen3-coder-480b-a35b" not in REQUIRES_REGION_PREFIX
        bid = "qwen.qwen3-coder-480b-a35b-v1:0"
        assert translate(bid) == bid

    def test_qwen3_coder_mantle_id_passes_through_verbatim(self, caplog):
        """The Mantle id differs from the runtime id and must NOT be rewritten."""
        mantle_id = "qwen.qwen3-coder-480b-a35b-instruct"
        with caplog.at_level("WARNING", logger="parrot.clients.amazon.models"):
            assert translate(mantle_id) == mantle_id
        assert not [r for r in caplog.records if r.levelname == "WARNING"]

    def test_glm5_same_id_on_both_endpoints(self):
        assert PUBLIC_TO_BEDROCK["glm-5"] == "zai.glm-5"
        assert translate("glm-5") == "zai.glm-5"
        assert translate("zai.glm-5") == "zai.glm-5"

    def test_glm5_is_never_prefixed(self):
        assert "glm-5" not in REQUIRES_REGION_PREFIX
        assert translate("zai.glm-5", region_prefix="us") == "zai.glm-5"

    def test_kimi_k25_same_id_on_both_endpoints(self):
        assert PUBLIC_TO_BEDROCK["kimi-k2.5"] == "moonshotai.kimi-k2.5"
        assert translate("kimi-k2.5") == "moonshotai.kimi-k2.5"
        assert translate("moonshotai.kimi-k2.5") == "moonshotai.kimi-k2.5"

    def test_kimi_k25_is_never_prefixed(self):
        assert "kimi-k2.5" not in REQUIRES_REGION_PREFIX
        assert translate("moonshotai.kimi-k2.5", region_prefix="us") == ("moonshotai.kimi-k2.5")

    def test_qwen_namespace_recognised_as_bedrock_shaped(self):
        assert _is_bedrock_id("qwen.qwen3-coder-480b-a35b-v1:0") is True
        assert _is_bedrock_id("meta.llama4-maverick-17b-instruct-v1:0") is True
