from functools import lru_cache

from app.config import get_settings
from app.store.base import Store
from app.store.dynamo import DynamoStore
from app.store.memory import MemoryStore

__all__ = ["DynamoStore", "MemoryStore", "Store", "get_store"]


@lru_cache
def get_store() -> Store:
    settings = get_settings()
    if settings.STORE == "dynamo":
        return DynamoStore(settings)
    return MemoryStore()
