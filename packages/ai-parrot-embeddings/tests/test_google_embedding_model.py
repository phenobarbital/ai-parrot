"""Offline tests for GoogleEmbeddingModel (HOTFIX-google-embedding-model-ctor-1).

Covers construction (direct and through the registry), the lazy per-instance
client, output-dimensionality reporting and the subclass that bypasses the
constructor. No network: ``google.genai.Client`` is replaced by a fake.
"""
from types import SimpleNamespace

import pytest

pytest.importorskip("google.genai")

import google.genai as genai

from parrot.embeddings.base import EmbeddingModel
from parrot.embeddings.google import GoogleEmbeddingModel
from parrot.embeddings.registry import EmbeddingRegistry


class _FakeModels:
    """Sync ``models`` surface of the fake client."""

    def __init__(self, client: "FakeGenaiClient"):
        self._client = client

    def embed_content(self, *, model, contents, config=None):
        self._client.embed_calls.append(
            {"model": model, "contents": list(contents), "config": config}
        )
        embeddings = [SimpleNamespace(values=[3.0, 4.0]) for _ in contents]
        return SimpleNamespace(embeddings=embeddings)


class _FakeAioModels:
    """Async ``aio.models`` surface of the fake client."""

    def __init__(self, client: "FakeGenaiClient"):
        self._client = client

    async def embed_content(self, *, model, contents, config=None):
        self._client.embed_calls.append(
            {"model": model, "contents": list(contents), "config": config}
        )
        embeddings = [SimpleNamespace(values=[3.0, 4.0]) for _ in contents]
        return SimpleNamespace(embeddings=embeddings)


class FakeGenaiClient:
    """Replacement for ``google.genai.Client`` that records how it was built
    and every ``embed_content`` call, returning ``[3.0, 4.0]`` per text."""

    def __init__(self, api_key=None, **kwargs):
        self.api_key = api_key
        self.kwargs = kwargs
        self.embed_calls = []
        self.models = _FakeModels(self)
        self.aio = SimpleNamespace(models=_FakeAioModels(self))


@pytest.fixture
def fake_genai_client(monkeypatch):
    """Patch ``google.genai.Client`` with the fake and clear the registry
    singleton before and after the test."""
    created = []

    def _factory(api_key=None, **kwargs):
        client = FakeGenaiClient(api_key=api_key, **kwargs)
        created.append(client)
        return client

    monkeypatch.setattr(genai, "Client", _factory)
    EmbeddingRegistry.instance().clear()
    yield created
    EmbeddingRegistry.instance().clear()


def test_constructs_with_and_without_model_name(fake_genai_client):
    """AC-1: construction works with and without an explicit model name."""
    default_model = GoogleEmbeddingModel()
    named_model = GoogleEmbeddingModel(model_name="gemini-embedding-001")

    assert default_model.model_name == "gemini-embedding-001"
    assert named_model.model_name == "gemini-embedding-001"


def test_registry_builds_google_model(fake_genai_client):
    """AC-2: the registry can construct the Google backend."""
    model = EmbeddingRegistry.instance().get_or_create_sync("gemini-embedding-001", "google")

    assert isinstance(model, GoogleEmbeddingModel)
    assert model.model_name == "gemini-embedding-001"


@pytest.mark.asyncio
async def test_encode_on_a_fresh_instance(fake_genai_client):
    """AC-3: encode/embed_query/embed_documents work with no prior setup."""
    model = GoogleEmbeddingModel()

    embeddings = await model.encode(["hello", "world"])
    assert embeddings == [[3.0, 4.0], [3.0, 4.0]]

    query = await model.embed_query("hello")
    assert query == [3.0, 4.0]

    documents = await model.embed_documents(["a", "b"])
    assert documents == [[3.0, 4.0], [3.0, 4.0]]


@pytest.mark.asyncio
async def test_encode_after_initialize_model(fake_genai_client):
    """AC-3: encode still works after ``initialize_model()`` ran."""
    model = GoogleEmbeddingModel()
    await model.initialize_model()

    embeddings = await model.encode(["hello"])
    assert embeddings == [[3.0, 4.0]]


@pytest.mark.asyncio
async def test_explicit_api_key_reaches_the_client(fake_genai_client):
    """AC-4: the client used by ``encode()`` was built with the given key."""
    model = GoogleEmbeddingModel(api_key="X")

    await model.encode(["hello"])

    assert len(fake_genai_client) == 1
    assert fake_genai_client[0].api_key == "X"


@pytest.mark.asyncio
async def test_client_is_lazy_and_built_once(fake_genai_client):
    """AC-4: no client exists before first use; one client per instance."""
    model = GoogleEmbeddingModel(api_key="X")
    assert fake_genai_client == []

    await model.encode(["one"])
    await model.encode(["two"])

    assert len(fake_genai_client) == 1
    assert len(fake_genai_client[0].embed_calls) == 2


@pytest.mark.asyncio
async def test_dimension_from_argument_and_from_response(fake_genai_client):
    """AC-5: dimension comes from the argument, else from the first vector."""
    with_dimension = GoogleEmbeddingModel(output_dimensionality=768)
    assert with_dimension.get_embedding_dimension() == 768

    without_dimension = GoogleEmbeddingModel()
    assert without_dimension.get_embedding_dimension() is None
    await without_dimension.encode(["hello"])
    assert without_dimension.get_embedding_dimension() == 2


@pytest.mark.asyncio
async def test_reduced_dimension_is_requested_and_normalised(fake_genai_client):
    """AC-6: the request carries the dimension and vectors are normalised."""
    model = GoogleEmbeddingModel(output_dimensionality=768)

    embeddings = await model.encode(["hello"])

    assert len(fake_genai_client) == 1
    call = fake_genai_client[0].embed_calls[0]
    assert call["config"] is not None
    assert call["config"].output_dimensionality == 768
    assert embeddings == [[0.6, 0.8]]


@pytest.mark.asyncio
async def test_subclass_that_bypasses_the_constructor(fake_genai_client):
    """AC-7: a subclass calling ``EmbeddingModel.__init__`` directly works."""

    class DownstreamGoogleModel(GoogleEmbeddingModel):
        def __init__(self, name: str):
            self.api_key = "subclass-key"
            self.output_dimensionality = None
            EmbeddingModel.__init__(self, name)
            self._create_embedding()

    model = DownstreamGoogleModel("gemini-embedding-001")

    embeddings = await model.encode(["hello"])

    assert embeddings == [[3.0, 4.0]]
    # One client from the explicit ``_create_embedding()`` call in the
    # subclass constructor, and one from the lazy ``client`` property.
    assert len(fake_genai_client) == 2
    assert all(client.api_key == "subclass-key" for client in fake_genai_client)
