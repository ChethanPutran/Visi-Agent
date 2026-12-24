import json
from typing import Optional

import redis.asyncio as redis

from src.shared.logging.logger import get_logger
from ...base import QueueProvider

logger = get_logger(__name__)

# A pop gives up after this long, so the worker is never stuck waiting on an idle queue
POP_TIMEOUT_SECONDS = 1


class RedisQueue(QueueProvider):
    """A first-in, first-out queue kept in a Redis list."""

    def __init__(self, queue_name: str, host: str = "localhost", port: int = 6379):
        self.queue_name = queue_name
        self.client = redis.Redis(host=host, port=port, decode_responses=True)

    async def push(self, item: dict) -> None:
        await self.client.lpush(self.queue_name, json.dumps(item))

    async def pop(self) -> Optional[dict]:
        """The oldest item, or None if none arrived within the timeout."""
        popped = await self.client.brpop(self.queue_name, timeout=POP_TIMEOUT_SECONDS)
        return json.loads(popped[1]) if popped else None

    async def get_size(self) -> int:
        return await self.client.llen(self.queue_name)

    async def clear(self) -> bool:
        try:
            await self.client.delete(self.queue_name)
            return True
        except redis.RedisError as e:
            logger.error(f"Error clearing queue: {e}")
            return False

    async def save_state(self) -> bool:
        return True  # Redis handles persistence

    async def load_state(self) -> bool:
        return True  # Redis handles persistence

    async def health_check(self) -> dict:
        try:
            return {"healthy": bool(await self.client.ping())}
        except redis.RedisError as e:
            logger.error(f"Redis health check failed: {e}")
            return {"healthy": False, "error": str(e)}
