"""Tests never touch the real network: anything but loopback raises."""

import socket
import urllib.parse
import urllib.request

import pytest

_LOCAL = {"127.0.0.1", "localhost", "::1", "[::1]", ""}


class NetworkBlocked(BaseException):  # not Exception: code with `except Exception` must not swallow it
    pass


def _host_of(target) -> str:
    url = target.full_url if hasattr(target, "full_url") else str(target)
    return (urllib.parse.urlparse(url).hostname or "").lower()


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    real_urlopen = urllib.request.urlopen
    real_open = urllib.request.OpenerDirector.open
    real_gai = socket.getaddrinfo

    def guard(host):
        if host not in _LOCAL:
            raise NetworkBlocked(f"test tried to reach the network: {host}")

    def urlopen(url, *a, **kw):
        guard(_host_of(url))
        return real_urlopen(url, *a, **kw)

    def opener_open(self, fullurl, *a, **kw):
        guard(_host_of(fullurl))
        return real_open(self, fullurl, *a, **kw)

    def getaddrinfo(host, *a, **kw):
        h = host.decode() if isinstance(host, bytes) else (host or "")
        guard(h.lower())
        return real_gai(host, *a, **kw)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", opener_open)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield


@pytest.fixture(autouse=True)
def _fast_overpass_pauses(monkeypatch):
    """The polite 2 s pause between Overpass queries and the 20 s retry wait
    are real in the app; tests that don't inject a fake sleep shouldn't wait."""
    from autosite import finder
    monkeypatch.setattr(finder, "OSM_PAUSE", 0.0)
    monkeypatch.setattr(finder, "OSM_RETRY_WAIT", 0.0)
    yield
