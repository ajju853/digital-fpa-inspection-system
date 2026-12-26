"""FPA-QA-009: per-IP rate limiting behind nginx.

Forwarded headers are honoured only when the TCP peer is a configured
trusted proxy (TRUSTED_PROXIES); otherwise they are spoofable and must
be ignored. Behind trusted nginx, distinct clients must land in
distinct per-IP buckets instead of collapsing into the proxy's.
"""
from starlette.requests import Request

from app.config import Settings
from app.rate_limit import buckets_for, client_ip


def _request(peer, headers=None):
    return Request({
        "type": "http", "method": "GET", "path": "/api/v1/machines",
        "headers": [(k.lower().encode(), v.encode())
                    for k, v in (headers or {}).items()],
        "client": (peer, 12345),
    })


def _settings(trusted=""):
    env = {"TRUSTED_PROXIES": trusted} if trusted else {}
    return Settings(env)


def test_forwarded_headers_ignored_without_trusted_proxy():
    req = _request("203.0.113.9", {"x-forwarded-for": "198.51.100.7",
                                    "x-real-ip": "198.51.100.7"})
    assert client_ip(req, _settings()) == "203.0.113.9"


def test_forwarded_headers_ignored_from_untrusted_peer():
    # Direct client spoofing XFF while some other proxy is trusted.
    req = _request("203.0.113.9", {"x-forwarded-for": "198.51.100.7"})
    assert client_ip(req, _settings("172.16.0.0/12")) == "203.0.113.9"


def test_client_ip_behind_trusted_nginx():
    req = _request("172.18.0.5", {"x-forwarded-for": "198.51.100.7",
                                   "x-real-ip": "198.51.100.7"})
    assert client_ip(req, _settings("172.16.0.0/12")) == "198.51.100.7"


def test_spoofed_xff_prefix_ignored_rightmost_untrusted_wins():
    # Client prepends a fake entry; nginx appends the real client.
    req = _request("172.18.0.5",
                   {"x-forwarded-for": "10.0.0.1, 198.51.100.7"})
    assert client_ip(req, _settings("172.16.0.0/12")) == "198.51.100.7"


def test_x_real_ip_fallback_and_malformed_forwarded_falls_back_to_peer():
    settings = _settings("172.16.0.0/12")
    req = _request("172.18.0.5", {"x-real-ip": "198.51.100.7"})
    assert client_ip(req, settings) == "198.51.100.7"
    bad = _request("172.18.0.5", {"x-forwarded-for": "not-an-ip"})
    assert client_ip(bad, settings) == "172.18.0.5"


def test_distinct_clients_behind_nginx_get_distinct_ip_buckets():
    settings = _settings("172.16.0.0/12")
    keys = set()
    for client in ("198.51.100.7", "198.51.100.8"):
        req = _request("172.18.0.5", {"x-forwarded-for": client})
        ip_buckets = [k for name, k, _ in buckets_for(req, settings)
                      if name == "global_ip"]
        assert ip_buckets == [f"global:ip:{client}"]
        keys.update(ip_buckets)
    assert len(keys) == 2
