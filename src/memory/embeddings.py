"""Turns text into vectors for the knowledge base, with FastEmbed.

FastEmbed runs the same Sentence Transformers model (`EMBEDDING_MODEL`,
default `all-MiniLM-L6-v2`) through ONNX Runtime instead of PyTorch. The
vectors are the same kind, but the app needs a few hundred MB of memory
instead of about 2 GB, so it fits on small free hosts.

This file only adapts FastEmbed to LangChain's `Embeddings` interface, so
the vector store does not know which library makes the vectors.
"""

from langchain_core.embeddings import Embeddings


class FastEmbedEmbeddings(Embeddings):
    def __init__(self, model_name: str) -> None:
        # Imported here: loading the model takes a few seconds, so only pay
        # for it when the knowledge base is really used.
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model_name)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
