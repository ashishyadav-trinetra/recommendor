"""
Redis cache service.

All recommendation results are cached by (query, limit, include_discontinued).
Cache key format: rec:{sha256(canonical_key)[:16]}
TTL is set from .env (default 24h).
"""
import json
import hashlib
import logging
from decimal import Decimal
import redis
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_client: redis.Redis | None = None


class _JSONEncoder(json.JSONEncoder):
    """Handles Decimal (price field) so Redis caching never crashes."""
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)


def get_client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            password=settings.redis_password,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
    return _client


def _make_key(query: str, limit: int, include_discontinued: bool) -> str:
    raw = f"{query.lower().strip()}|{limit}|{include_discontinued}"
    return "rec:" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def get_cached(query: str, limit: int, include_discontinued: bool) -> dict | None:
    """Return cached result dict or None on miss/error."""
    try:
        key = _make_key(query, limit, include_discontinued)
        raw = get_client().get(key)
        if raw:
            logger.debug(f"Cache HIT: {key}")
            return json.loads(raw)
        logger.debug(f"Cache MISS: {key}")
        return None
    except Exception as e:
        logger.warning(f"Redis get error: {e}")
        return None


def set_cached(query: str, limit: int, include_discontinued: bool, data: dict) -> None:
    """Cache a result dict. Silently swallows Redis errors."""
    try:
        key = _make_key(query, limit, include_discontinued)
        get_client().setex(key, settings.redis_ttl, json.dumps(data, cls=_JSONEncoder))
        logger.debug(f"Cache SET: {key} (TTL={settings.redis_ttl}s)")
    except Exception as e:
        logger.warning(f"Redis set error: {e}")


def invalidate_all() -> int:
    """Flush all rec:* keys. Returns number of deleted keys."""
    try:
        client = get_client()
        keys = client.keys("rec:*")
        if keys:
            return client.delete(*keys)
        return 0
    except Exception as e:
        logger.warning(f"Redis flush error: {e}")
        return 0


def ping() -> bool:
    try:
        return get_client().ping()
    except Exception:
        return False