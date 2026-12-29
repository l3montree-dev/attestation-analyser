from urllib.parse import urlsplit


def get_host(uri: str | None) -> str | None:
    if not uri:
        return None

    uri = uri.strip()

    # Required for urlsplit to recognize the host
    if "://" not in uri:
        uri = f"//{uri}"

    try:
        host = urlsplit(uri).hostname
    except ValueError:
        return None

    return host.removeprefix("www.") if host else None
