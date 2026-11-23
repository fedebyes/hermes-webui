"""Per-credential OpenCode Go plan windows in the pool snapshot.

``_local_pool_snapshot('opencode-go')`` probes each pooled credential's own ``/usage``
endpoint so the panel can show what every paid plan has used. The probe is best-effort:
a 401, a timeout or a non-JSON body must leave the row exactly as the old probe-free
snapshot had it (``plan: None``, ``windows: []``), and N credentials must cost at most N
HTTP calls per minute.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import api.providers as providers

USAGE_BODY_TWO_PLANS = {
    "usage": {
        "rolling": {"percent": 7, "resetsAt": "2026-11-23T15:56:36.000Z", "status": "ok"},
        "weekly": {"percent": 2, "resetsAt": "2026-11-30T00:00:00.000Z", "status": "ok"},
        "monthly": {"percent": 1, "resetsAt": "2026-12-23T08:43:20.000Z", "status": "ok"},
    }
}

USAGE_BODY_SECOND_PLAN = {
    "usage": {
        "rolling": {"percent": 20, "resetsAt": "2026-11-23T13:07:56.000Z"},
        "weekly": {"percent": 14, "resetsAt": "2026-11-30T00:00:00.000Z"},
        "monthly": {"percent": 98, "resetsAt": "2026-12-01T21:27:12.000Z"},
    }
}


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        return self._payload if size is None or size < 0 else self._payload[:size]


class _Opener:
    """Records every request and answers from a queue of bodies (or raises)."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if self.outcomes else RuntimeError("no outcome queued")
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            outcome = outcome()
        if isinstance(outcome, (bytes, bytearray)):
            outcome = json.loads(bytes(outcome))
        return _FakeResponse(json.dumps(outcome).encode("utf-8"))


def _entry(label, token, entry_id=None, base_url=None, last_status="available"):
    payload = {
        "label": label,
        "source": "user",
        "key_source": "",
        "last_status": last_status,
        "last_status_at": None,
        "last_error_code": None,
        "last_error_reset_at": None,
        "access_token": token,
    }
    if entry_id:
        payload["id"] = entry_id
    if base_url:
        payload["base_url"] = base_url
    return payload


@pytest.fixture(autouse=True)
def _fresh_cache():
    providers._POOL_USAGE_CACHE.clear()
    yield
    providers._POOL_USAGE_CACHE.clear()


def _patch_pool(monkeypatch, payloads):
    monkeypatch.setattr(providers, "_pool_entry_payloads", lambda provider: list(payloads))


def _patch_opener(monkeypatch, opener):
    monkeypatch.setattr(providers, "_BEARER_QUOTA_OPENER", SimpleNamespace(open=opener.open))
    return opener


def test_probe_fills_windows_for_every_credential(monkeypatch):
    _patch_pool(monkeypatch, [_entry("api-key-2", "tok-a", "c8d366"), _entry("api-key-3", "tok-b", "e592e3")])
    opener = _patch_opener(monkeypatch, _Opener(USAGE_BODY_TWO_PLANS, USAGE_BODY_SECOND_PLAN))

    snapshot = providers._local_pool_snapshot("opencode-go")

    assert snapshot is not None
    rows = snapshot.pool["credentials"]
    assert [row["label"] for row in rows] == ["api-key-2", "api-key-3"]
    # The live endpoint reports no plan tier, so the credential label names the plan.
    assert [row["plan"] for row in rows] == ["api-key-2", "api-key-3"]

    first, second = rows
    assert [w["name"] for w in first["windows"]] == ["rolling", "weekly", "monthly"]
    assert [w["label"] for w in first["windows"]] == ["5-hour", "Weekly", "Monthly"]
    assert [w["used_percent"] for w in first["windows"]] == [7.0, 2.0, 1.0]
    assert [w["remaining_percent"] for w in first["windows"]] == [93.0, 98.0, 99.0]
    assert first["windows"][0]["reset_at"] == "2026-11-23T15:56:36.000Z"
    assert first["windows"][0]["resets_at"] == first["windows"][0]["reset_at"]
    assert [w["limit_window_seconds"] for w in first["windows"]] == [18000, 604800, 2592000]
    assert [w["used_percent"] for w in second["windows"]] == [20.0, 14.0, 98.0]

    assert len(opener.requests) == 2
    req = opener.requests[0]
    assert req.full_url == "https://opencode.ai/zen/go/v1/usage"
    assert req.get_header("Authorization") == "Bearer tok-a"
    assert req.get_header("User-agent") == "hermes-webui/1.0"
    assert req.get_header("X-opencode-session")


def test_probe_prefers_a_plan_name_from_the_payload(monkeypatch):
    _patch_pool(monkeypatch, [_entry("api-key-2", "tok-a", "c8d366")])
    _patch_opener(monkeypatch, _Opener({**USAGE_BODY_TWO_PLANS, "plan": "Go Pro"}))

    rows = providers._local_pool_snapshot("opencode-go").pool["credentials"]

    assert rows[0]["plan"] == "Go Pro"


def test_probe_uses_the_entry_base_url(monkeypatch):
    _patch_pool(monkeypatch, [_entry("api-key-2", "tok-a", "c8d366", base_url="https://proxy.example/zen/go/v1")])
    opener = _patch_opener(monkeypatch, _Opener(USAGE_BODY_TWO_PLANS))

    providers._local_pool_snapshot("opencode-go")

    assert opener.requests[0].full_url == "https://proxy.example/zen/go/v1/usage"


@pytest.mark.parametrize("outcome", [
    providers.urllib.error.HTTPError("u", 401, "Unauthorized", {}, None),
    TimeoutError("timed out"),
    b"<html>not json</html>",
])
def test_probe_failure_leaves_the_row_as_before(monkeypatch, outcome):
    _patch_pool(monkeypatch, [_entry("api-key-2", "tok-a", "c8d366")])
    _patch_opener(monkeypatch, _Opener(outcome))

    snapshot = providers._local_pool_snapshot("opencode-go")

    row = snapshot.pool["credentials"][0]
    assert row["plan"] is None
    assert row["windows"] == []
    assert row["status"] == "available"
    assert snapshot.available is True


def test_probe_without_a_token_does_not_call_out(monkeypatch):
    _patch_pool(monkeypatch, [_entry("no-token", "", "c8d366")])
    opener = _patch_opener(monkeypatch, _Opener(USAGE_BODY_TWO_PLANS))

    row = providers._local_pool_snapshot("opencode-go").pool["credentials"][0]

    assert opener.requests == []
    assert (row["plan"], row["windows"]) == (None, [])


def test_two_calls_inside_the_ttl_make_one_request_per_credential(monkeypatch):
    _patch_pool(monkeypatch, [_entry("api-key-2", "tok-a", "c8d366"), _entry("api-key-3", "tok-b", "e592e3")])
    opener = _patch_opener(monkeypatch, _Opener(
        USAGE_BODY_TWO_PLANS, USAGE_BODY_SECOND_PLAN,
        USAGE_BODY_TWO_PLANS, USAGE_BODY_SECOND_PLAN,
    ))

    providers._local_pool_snapshot("opencode-go")
    second = providers._local_pool_snapshot("opencode-go")

    assert len(opener.requests) == 2
    assert [w["used_percent"] for w in second.pool["credentials"][1]["windows"]] == [20.0, 14.0, 98.0]


def test_a_cached_failure_is_not_re_probed_within_the_ttl(monkeypatch):
    _patch_pool(monkeypatch, [_entry("api-key-2", "tok-a", "c8d366")])
    opener = _patch_opener(monkeypatch, _Opener(TimeoutError("timed out")))

    providers._local_pool_snapshot("opencode-go")
    row = providers._local_pool_snapshot("opencode-go").pool["credentials"][0]

    assert len(opener.requests) == 1
    assert row["windows"] == []


def test_other_providers_are_never_probed(monkeypatch):
    _patch_pool(monkeypatch, [_entry("Cred 1", "tok-a", "c8d366")])
    opener = _patch_opener(monkeypatch, _Opener(USAGE_BODY_TWO_PLANS))

    rows = providers._local_pool_snapshot("google").pool["credentials"]

    assert opener.requests == []
    assert (rows[0]["plan"], rows[0]["windows"]) == (None, [])


def test_serializer_output_for_an_all_empty_pool_is_unchanged(monkeypatch):
    """An all-empty pool serializes exactly as the probe-free code did."""
    payloads = [
        _entry("api-key-2", "tok-a", "c8d366"),
        _entry("api-key-3", "", "e592e3"),
    ]
    _patch_pool(monkeypatch, payloads)
    opener = _patch_opener(monkeypatch, _Opener(
        providers.urllib.error.HTTPError("u", 401, "Unauthorized", {}, None),
    ))

    snapshot = providers._local_pool_snapshot("opencode-go")
    serialized = providers._serialize_account_usage_snapshot(snapshot)

    assert len(opener.requests) == 1  # the tokenless second entry never calls out
    fetched_at = serialized["fetched_at"]
    del serialized["fetched_at"]
    assert serialized == {
        "provider": "opencode-go",
        "source": "local_pool",
        "title": "Credential pool",
        "plan": None,
        "windows": [],
        "details": ["2/2 credentials available"],
        "available": True,
        "unavailable_reason": None,
        "pool": {
            "total_credentials": 2,
            "queried_credentials": 0,
            "available_credentials": 2,
            "exhausted_credentials": 0,
            "dead_credentials": 0,
            "failed_credentials": 0,
            "plans": [],
            "next_reset_at": None,
            "best_remaining_by_window": [],
            "credentials": [
                {
                    "label": "api-key-2",
                    "status": "available",
                    "plan": None,
                    "windows": [],
                    "details": [],
                    "unavailable_reason": None,
                    "retry_after": None,
                    "fetched_at": None,
                },
                {
                    "label": "api-key-3",
                    "status": "available",
                    "plan": None,
                    "windows": [],
                    "details": [],
                    "unavailable_reason": None,
                    "retry_after": None,
                    "fetched_at": None,
                },
            ],
        },
    }
    assert isinstance(fetched_at, str)
