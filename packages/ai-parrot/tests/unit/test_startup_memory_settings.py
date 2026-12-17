"""Settings that bound the memory of an agent server: ONNX graph directory, skill encoder and REPL workers."""

import asyncio
import sys
import types
from pathlib import Path

import pytest

from parrot import conf
from parrot.bots.guardrails.base import GuardrailStage
from parrot.bots.guardrails.builtin import prompt_injection as pi_module
from parrot.bots.guardrails.config import build_pipelines_from_config
from parrot.bots.guardrails.registry import build_guardrails
from parrot.skills import store
from parrot.tools.pythonrepl import PythonREPLTool, default_worker_config
from parrot.tools.repl_worker.protocol import WorkerConfig


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    """A cached HF snapshot, with the local directory enabled but not exported yet."""
    root = tmp_path / "snapshot"
    graph = root / pi_module._ONNX_GRAPH_REPO_PATH
    graph.parent.mkdir(parents=True)
    graph.write_bytes(b"graph")
    (root / "config.json").write_text('{"id2label": {"0": "SAFE", "1": "INJECTION"}}')
    (root / "tokenizer.json").write_text("{}")
    monkeypatch.delenv("PARROT_INJECTION_ONNX_DIR", raising=False)
    monkeypatch.setattr(pi_module, "_LOCAL_ONNX_DIR", tmp_path / "onnx" / "model")
    monkeypatch.setattr(pi_module, "_probe_cached_onnx_snapshot", lambda: root)
    return root


@pytest.fixture
def fake_ort(monkeypatch):
    """ONNX Runtime and transformers stand-ins; a session with an output path writes the graph there."""
    loaded: list[str] = []

    class SessionOptions:
        optimized_model_filepath = ""

        def add_session_config_entry(self, key, value):
            pass

    class InferenceSession:
        def __init__(self, path, sess_options=None, providers=None):
            loaded.append(path)
            if sess_options.optimized_model_filepath:
                Path(sess_options.optimized_model_filepath).write_bytes(b"exported")

        def get_inputs(self):
            return []

    ort = types.ModuleType("onnxruntime")
    ort.SessionOptions = SessionOptions
    ort.InferenceSession = InferenceSession
    ort.GraphOptimizationLevel = types.SimpleNamespace(ORT_DISABLE_ALL=0)
    transformers = types.ModuleType("transformers")
    transformers.AutoTokenizer = types.SimpleNamespace(from_pretrained=lambda path, **kwargs: object())
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    return loaded


def test_onnx_dir_always_has_a_default():
    assert isinstance(conf.PARROT_INJECTION_ONNX_DIR, Path)


def test_first_resolution_exports_the_local_graph_and_the_next_one_reuses_it(snapshot, fake_ort):
    target = pi_module._LOCAL_ONNX_DIR

    engine = pi_module._resolve_injection_engine()

    assert engine.model_id == pi_module._ONNX_MODEL_ID
    assert sorted(p.name for p in target.iterdir()) == ["config.json", "model.onnx", "tokenizer.json"]
    assert [p.name for p in target.parent.iterdir()] == [target.name]  # no staging leftovers
    assert fake_ort[-1] == str(target / "model.onnx")

    fake_ort.clear()
    pi_module._resolve_injection_engine(force_reresolve=True)
    assert fake_ort == [str(target / "model.onnx")]


def test_failed_export_falls_back_to_the_cached_snapshot(snapshot, fake_ort, monkeypatch):
    def fail(*args):
        raise OSError("read-only file system")

    monkeypatch.setattr(pi_module, "_export_external_graph", fail)

    engine = pi_module._resolve_injection_engine()

    assert engine.engine_name == "onnx"
    assert fake_ort == [str(snapshot / pi_module._ONNX_GRAPH_REPO_PATH)]


def test_concurrent_export_keeps_the_first_result(snapshot, fake_ort):
    target = pi_module._LOCAL_ONNX_DIR
    target.mkdir(parents=True)
    (target / "model.onnx").write_bytes(b"other worker")

    pi_module._export_external_graph(snapshot, target)

    assert (target / "model.onnx").read_bytes() == b"other worker"
    assert [p.name for p in target.parent.iterdir()] == [target.name]


def test_warmup_downloads_only_without_a_local_graph(snapshot, monkeypatch):
    calls = []
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda *args, **kwargs: calls.append(kwargs["force_download"])
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    target = pi_module._LOCAL_ONNX_DIR

    pi_module._download_onnx_snapshot(False)
    assert calls == [False]

    target.mkdir(parents=True)
    (target / "model.onnx").write_bytes(b"graph")
    pi_module._download_onnx_snapshot(False)
    assert calls == [False]

    pi_module._download_onnx_snapshot(True)
    assert calls == [False, True]
    assert not target.exists()  # exported again from the new snapshot


@pytest.mark.parametrize("cached", [True, False])
def test_skill_encoder_prefers_the_local_cache(monkeypatch, cached):
    calls = []

    def sentence_transformer(name, **kwargs):
        calls.append(kwargs)
        if kwargs.get("local_files_only") and not cached:
            raise OSError("not cached")
        return name

    module = types.SimpleNamespace(SentenceTransformer=sentence_transformer)
    monkeypatch.setattr("parrot._imports.lazy_import", lambda *args, **kwargs: module)

    assert store._load_skill_encoder("some/model") == "some/model"
    assert calls == ([{"local_files_only": True}] if cached else [{"local_files_only": True}, {}])


def test_repl_tool_uses_the_worker_settings(monkeypatch):
    monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 3)
    monkeypatch.setattr(conf, "PYTHON_REPL_PREWARM_WORKERS", 0)
    monkeypatch.setattr(conf, "PYTHON_REPL_IDLE_TTL_SECONDS", 60)

    tool = PythonREPLTool()

    assert tool._worker_config == WorkerConfig(max_workers=3, prewarm_pool_size=0, idle_ttl_seconds=60)
    assert tool._repl_executor._max_workers == 3
    explicit = WorkerConfig(max_workers=1)
    assert PythonREPLTool(worker_config=explicit)._worker_config is explicit


@pytest.mark.parametrize(
    ("name", "value"),
    [("PYTHON_REPL_MAX_WORKERS", -1), ("PYTHON_REPL_PREWARM_WORKERS", -1), ("PYTHON_REPL_IDLE_TTL_SECONDS", 0)],
)
def test_invalid_worker_settings_are_rejected(monkeypatch, name, value):
    monkeypatch.setattr(conf, name, value)
    with pytest.raises(ValueError, match=name):
        default_worker_config()


def test_injection_kill_switch_removes_every_guardrail(monkeypatch):
    monkeypatch.setattr(pi_module, "_resolve_injection_engine", lambda *args: None)
    instance = pi_module.PromptInjectionGuardrail()
    spec = ["prompt_injection", {"name": "prompt_injection", "block_on_threat": True}, instance, "secrets"]
    assert len(build_guardrails(spec)) == 4

    monkeypatch.setattr(conf, "PARROT_INJECTION_DETECTION_ENABLED", False)

    assert [g.name for g in build_guardrails(spec)] == ["secrets"]
    assert "prompt_injection" not in [g.name for g in build_guardrails(["security"])]
    default_bot = build_pipelines_from_config(legacy_flags={"injection_detection": True})
    assert not default_bot[GuardrailStage.INPUT].guardrails


def test_injection_kill_switch_loads_and_downloads_nothing(monkeypatch):
    def fail(*args):
        raise AssertionError("must not run")

    monkeypatch.setattr(conf, "PARROT_INJECTION_DETECTION_ENABLED", False)
    monkeypatch.setattr(pi_module, "_do_resolve_injection_engine", fail)
    monkeypatch.setattr(pi_module, "_download_onnx_snapshot", fail)

    assert pi_module._resolve_injection_engine(True) is None
    assert asyncio.run(pi_module.warmup_injection_model()) == "disabled"


def test_injection_kill_switch_skips_the_pageindex_scan(monkeypatch):
    from parrot.knowledge.pageindex.toolkit import PageIndexToolkit

    monkeypatch.setattr(conf, "PARROT_INJECTION_DETECTION_ENABLED", False)
    toolkit = types.SimpleNamespace(_scan_injection=True)
    assert asyncio.run(PageIndexToolkit._scan(toolkit, [object()])) is None
