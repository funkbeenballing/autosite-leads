import json
import ssl
import sys
import types
import urllib.error
import urllib.request

import pytest

from conftest import NetworkBlocked
from autosite import geocode, net, osm, places


@pytest.fixture(autouse=True)
def fresh_context():
    net.ssl_context.cache_clear()
    yield
    net.ssl_context.cache_clear()


def test_context_uses_certifi_when_available(monkeypatch):
    seen = {}
    fake = types.SimpleNamespace(where=lambda: "/tmp/fake-ca.pem")
    monkeypatch.setitem(sys.modules, "certifi", fake)

    real = ssl.create_default_context

    def create(*a, **kw):
        seen.update(kw)
        return real()
    monkeypatch.setattr(net.ssl, "create_default_context", create)
    ctx = net.ssl_context()
    assert seen == {"cafile": "/tmp/fake-ca.pem"}
    assert net.ssl_context() is ctx           # cached


def test_context_falls_back_without_certifi(monkeypatch):
    monkeypatch.setitem(sys.modules, "certifi", None)   # import raises ImportError
    ctx = net.ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_verification_is_never_disabled():
    ctx = net.ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


class _Resp:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.body).encode()


def _capture(monkeypatch, body):
    calls = []

    def fake(req, timeout=None, **kw):
        calls.append(kw)
        return _Resp(body)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return calls


def test_osm_geocode_and_places_pass_a_context(monkeypatch):
    calls = _capture(monkeypatch, {"elements": []})
    osm.http_transport()("q")
    geocode.http_transport(min_interval=0)("https://nominatim.openstreetmap.org/search?q=x")
    places.http_transport("key")({})
    assert len(calls) == 3
    assert all(isinstance(c.get("context"), ssl.SSLContext) for c in calls)


def test_net_urlopen_still_hits_the_network_guard():
    with pytest.raises(NetworkBlocked):
        net.urlopen(urllib.request.Request("https://overpass-api.de/api/interpreter"), timeout=1)


def test_geocode_cert_error_message(monkeypatch):
    err = urllib.error.URLError(ssl.SSLCertVerificationError(
        1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired"))

    def boom(req, timeout=None, **kw):
        raise err
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.http_transport(min_interval=0)("https://nominatim.openstreetmap.org/search")
    assert str(e.value) == osm.MSG_CERT and "CERTIFICATE_VERIFY_FAILED" in e.value.detail


def test_geocode_total_failure_with_cert_errors_says_cert(monkeypatch):
    from autosite import db
    conn = db.connect(":memory:")
    db.init_db(conn)
    cert = geocode.GeocodeError(osm.MSG_CERT, "x")

    def geo(url):
        raise cert

    def over(q):
        raise osm.OSMError(osm.MSG_CERT, "y")
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.resolve_area(conn, "Nowhereville, ZZ", transport=geo, overpass=over)
    assert str(e.value) == osm.MSG_CERT
