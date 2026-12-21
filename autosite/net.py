"""One place that opens HTTPS connections to outside hosts.

Python on Windows uses the Windows certificate store, which goes stale on
some PCs ("certificate has expired" for perfectly good sites). certifi is the
standard CA bundle, so we use it whenever it is installed. Verification is
never turned off.
"""

from __future__ import annotations

import functools
import ssl
import urllib.request


@functools.lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def urlopen(req, timeout: float):
    # Look urllib.request.urlopen up at call time so test guards/patches apply.
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())
