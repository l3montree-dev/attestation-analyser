from functools import cache

from pyrate_limiter import Duration, Limiter, Rate
from requests_cache import CachedSession
from requests_ratelimiter import LimiterAdapter

from attestation_analyser.config import settings
from attestation_analyser.log import log


def _adapter(limits: list[tuple[int, int]]) -> LimiterAdapter:
    rates = [
        Rate(requests, interval * Duration.SECOND) for requests, interval in limits
    ]
    # per_host=False is fine because we have different LimiterAdapter instances per host
    # anyway.
    return LimiterAdapter(limiter=Limiter(rates), per_host=False)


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
    if settings.request_user_agent:
        session.headers.update({"User-Agent": settings.request_user_agent})
    session.hooks["response"].append(_log_response)
    for host, limits in settings.request_limits.items():
        session.mount(f"https://{host}", _adapter(limits))
    return session
