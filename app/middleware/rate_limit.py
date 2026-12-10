
from fastapi import Request, HTTPException

from app.dependencies import redis_client
from app.config import settings


RATE_LIMIT_SCRIPT = """
local current = redis.call('INCR', KEYS[1])

if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end

local ttl = redis.call('TTL', KEYS[1])

return {current, ttl}
"""


async def rate_limit(request: Request):

    client_ip = (
        request.client.host
        if request.client
        else "unknown"
    )

    key = f"rate_limit:{client_ip}"

    result = await redis_client.eval(
        RATE_LIMIT_SCRIPT,
        1,
        key,
        settings.RATE_LIMIT_WINDOW_SECONDS,
    )

    requests_count = int(result[0])
    ttl = int(result[1])

    if requests_count > settings.RATE_LIMIT_REQUESTS:
        raise HTTPException(
            status_code=429,
            detail="Too many requests",
            headers={"Retry-After": str(max(ttl, 0))},
        )
