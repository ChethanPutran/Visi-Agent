from __future__ import annotations
from typing import List, Dict, Any, Optional
from pydantic import SecretStr
from pinecone import Pinecone

from src.shared.logging.logger import get_logger
from src.shared.config.settings import settings

from ...base.base_vector_store import VectorStoreProvider

logger = get_logger(__name__)

class PineconeVectorProvider(VectorStoreProvider):
    def __init__(self, index_name: str, api_key: SecretStr, environment: str):
        self.pc = Pinecone(api_key=api_key)
        self.index_name = index_name
        self.index = self.pc.Index(index_name)
        logger.info(f"Connected to Pinecone index: {index_name}")

    async def upsert_vectors(self, vectors: List[Dict[str, Any]], namespace: Optional[str] = None):
        """
        Expects vectors in format: 
        {'id': 'val', 'values': [...], 'metadata': {...}}
        """
        try:
            # Pinecone upsert is synchronous in the SDK, but we wrap it
            self.index.upsert(vectors=vectors, namespace=namespace)
            logger.info(f"Upserted {len(vectors)} vectors to Pinecone")
        except Exception as e:
            logger.error(f"Pinecone upsert failed: {e}")
            raise

    async def query_vectors(self, query_vector: List[float], top_k: int = 5, 
                            filters: Optional[Dict[str, Any]] = None, 
                            namespace: Optional[str] = None) -> List[Dict[str, Any]]:
        try:
            response = self.index.query(
                vector=query_vector,
                top_k=top_k,
                filter=filters,
                namespace=namespace,
                include_metadata=True
            )
            # Standardize output format
            return [
                {
                    "id": match["id"],
                    "score": match["score"],
                    "metadata": match["metadata"]
                } for match in response["matches"]
            ]
        except Exception as e:
            logger.error(f"Pinecone query failed: {e}")
            return []

    async def delete_vectors(self, ids: List[str], namespace: Optional[str] = None):
        self.index.delete(ids=ids, namespace=namespace)

    async def delete_all(self, namespace: Optional[str] = None):
        self.index.delete(delete_all=True, namespace=namespace)
