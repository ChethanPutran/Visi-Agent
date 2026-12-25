"""The API starts without waiting for libraries and models that only some requests need."""
import subprocess
import sys

from langchain_core.embeddings import Embeddings

from src.shared.storage.providers.vector.lazy_embeddings import LazyEmbeddings

SLOW = {"torch", "whisper", "sentence_transformers", "chromadb", "pinecone", "boto3"}


def test_importing_the_api_loads_no_slow_library() -> None:
    code = "import sys, src.services.api_gateway.app.main; print(' '.join(sys.modules))"
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=True)
    assert not SLOW & set(done.stdout.split())


def test_the_search_model_is_loaded_once_when_first_needed() -> None:
    loads = []

    class Model(Embeddings):
        def embed_documents(self, texts: list) -> list:
            return [[1.0] for _ in texts]

        def embed_query(self, text: str) -> list:
            return [2.0]

    lazy = LazyEmbeddings(lambda: loads.append(1) or Model())
    assert loads == []
    assert (lazy.embed_query("a"), lazy.embed_documents(["b"])) == ([2.0], [[1.0]])
    assert loads == [1]
