from typing import Any, List, Optional, Union
import numpy as np
from navconfig import config
# This file is part of Parrot, an open-source project.
from .base import EmbeddingModel

class GoogleEmbeddingModel(EmbeddingModel):
    """A wrapper class for Google Embedding models using the Gemini API.
    """
    model_name: str = "gemini-embedding-001"
    # Class-level default: subclasses that call ``EmbeddingModel.__init__``
    # directly never run this constructor, so ``_client`` must exist on the
    # class for the ``client`` property to work on them.
    _client: Any = None

    def __init__(self, model_name: str = None, output_dimensionality: int = None, **kwargs):
        self.api_key = kwargs.pop('api_key', config.get('GOOGLE_API_KEY'))
        if model_name:
            self.model_name = model_name
        self.output_dimensionality = output_dimensionality
        super().__init__(model_name=self.model_name, **kwargs)
        # The base constructor resets ``_dimension`` to None; record the
        # requested output dimensionality after it runs.
        self._dimension = output_dimensionality

    def _create_embedding(self, model_name: str = None, **kwargs) -> Any:
        """
        Creates and returns a Google Embedding model instance.

        Args:
            model_name: The name of the Google model to load.

        Returns:
            An instance of Google Embedding model.
        """
        from google import genai
        if model_name:
            self.model_name = model_name
        self.logger.info(
            f"Loading embedding model '{self.model_name}'"
        )
        return genai.Client(api_key=self.api_key)

    @property
    def client(self) -> Any:
        """Return the Google GenAI client, creating it lazily on first use.

        The client is owned by this instance (never routed through the
        registry-backed ``model`` property) so an explicit ``api_key``
        always reaches the client that serves ``encode()``.

        Returns:
            The ``google.genai.Client`` for this instance.
        """
        if self._client is None:
            self._client = self._create_embedding(model_name=self.model_name)
        return self._client

    def _normalize_embeddings(self, embeddings: List[Any]) -> List[List[float]]:
        if not self.output_dimensionality or self.output_dimensionality == 3072:
            return [e.values for e in embeddings]
        
        # Normalize embeddings for lower dimensions
        normalized = []
        for embedding in embeddings:
            if hasattr(embedding, 'values'):
                val = np.array(embedding.values)
            else:
                val = np.array(embedding)
            norm = np.linalg.norm(val)
            if norm > 0:
                val = val / norm
            normalized.append(val.tolist())
        return normalized

    async def encode(self, texts: List[str], **kwargs) -> List[List[float]]:
        from google.genai import types
        
        call_kwargs = {
            "model": self.model_name,
            "contents": texts
        }
        if self.output_dimensionality:
            call_kwargs["config"] = types.EmbedContentConfig(
                output_dimensionality=self.output_dimensionality
            )
            
        if hasattr(self.client, 'aio'):
            result = await self.client.aio.models.embed_content(**call_kwargs)
        else:
            result = self.client.models.embed_content(**call_kwargs)
            
        if self.output_dimensionality:
            return self._normalize_embeddings(result.embeddings)
        embeddings = [e.values for e in result.embeddings]
        if embeddings and not self._dimension:
            # Keep a record of the dimension reported by the service when not set
            self._dimension = len(embeddings[0])
        return embeddings

    async def embed_query(
        self,
        text: str,
        as_nparray: bool = False
    ) -> Union[List[float], List[np.ndarray]]:
        embeddings = await self.encode([text])
        embedding = embeddings[0]

        if as_nparray:
            return [np.array(embedding)]
        return embedding

    async def embed_documents(
        self,
        texts: List[str],
        batch_size: Optional[int] = None
    ) -> List[List[float]]:
        return await self.encode(texts)
