from functools import cache

from requests_cache import CachedSession
from requests_ratelimiter import LimiterAdapter

from attestation_analyser.config import settings
from attestation_analyser.log import log


def _adapter(min_interval: float) -> LimiterAdapter:
    return LimiterAdapter(per_minute=max(1, round(60 / min_interval)), burst=1)


def _log_response(response, *args, **kwargs):
    from_cache = getattr(response, "from_cache", False)
    log.debug(
        f"{response.request.method} {response.url} (cached={from_cache}, "
        f"code={response.status_code})"
    )
    return response


@cache
def get_session() -> CachedSession:
    """Cached session setup with rate limiting as configured in the settings per host.
    !! Also caching POST requests because we only need them for data fetching anyway !!
    Also sets User-Agent header if configured in settings and logs response and cache
    retrieval.
    """
    session = CachedSession(
        settings.cache_path,
        allowable_methods=["GET", "POST"],
        expire_after=settings.cache_expiry,
    )
    if settings.requests_user_agent:
        session.headers.update({"User-Agent": settings.requests_user_agent})
    session.hooks["response"].append(_log_response)
    for host, interval in settings.request_min_interval_sec.items():
        session.mount(f"https://{host}", _adapter(interval))
    return session
