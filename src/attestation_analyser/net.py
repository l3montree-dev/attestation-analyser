from functools import cache

from requests_cache import CachedSession
from requests_ratelimiter import LimiterAdapter

from attestation_analyser.config import settings


def _adapter(min_interval: float) -> LimiterAdapter:
    return LimiterAdapter(per_minute=max(1, round(60 / min_interval)), burst=1)


@cache
def get_session() -> CachedSession:
    """Cached session setup with rate limiting as configured in the settings per host.
    !! Also caching POST requests because we only need them for data fetching anyway !!"""
    session = CachedSession(
        settings.cache_path,
        allowable_methods=["GET", "POST"],
        expire_after=settings.cache_expiry,
    )
    for host, interval in settings.request_min_interval_sec.items():
        session.mount(f"https://{host}", _adapter(interval))
    return session
