"""Cliente de Redis asíncrono (`redis.asyncio`): nunca se usa el cliente síncrono."""

from redis.asyncio import Redis

from ops_platform.settings import Settings


def create_redis(settings: Settings) -> Redis:
    return Redis.from_url(settings.redis_url, decode_responses=True)
