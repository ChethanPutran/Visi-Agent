"""An embedding model that is loaded when first needed, so that the API does not wait for it to start."""
import threading
from typing import Callable, List, Optional

from langchain_core.embeddings import Embeddings


class LazyEmbeddings(Embeddings):
    def __init__(self, load: Callable[[], Embeddings]) -> None:
        self._load = load
        self._model: Optional[Embeddings] = None
        self._lock = threading.Lock()

    def model(self) -> Embeddings:
        """The loaded model. Whoever asks while it is loading waits for it."""
        with self._lock:
            if self._model is None:
                self._model = self._load()
        return self._model

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return self.model().embed_documents(texts)

    def embed_query(self, text: str) -> List[float]:
        return self.model().embed_query(text)
