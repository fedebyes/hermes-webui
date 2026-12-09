"""Regression test: an out-of-band pool edit must bust the 24h credential cache.

Rotating the default credential is `hermes auth priority <provider> <id> 0` run
from a shell, i.e. a rewrite of auth.json the running server never sees an event
for. `_pool_entry_payloads` caches the loaded pool for 24 h, and the quota
surfaces (the core chip, the peak-spend pill) read entry 0 as "the credential
that serves the next request" — so without a fingerprint check the chip kept
printing the PREVIOUS key's usage for a day (measured 2026-12-10: pill showed
97 % from api-key-2 while api-key-3, priority 0, sat at 6 %).

Two behaviours are pinned here:
  1. a priority change busts the cache immediately (no TTL wait, no restart);
  2. a token-refresh rewrite, which churns auth.json every ~14 minutes, does NOT
     — otherwise the cache would be dead by design and every cold path would pay
     a full load_pool().
"""
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import api.config as config  # noqa: E402


class _FakeEntry:
    def __init__(self, label, priority):
        self.label = label
        self.priority = priority
        self.source = "manual"
        self.key_source = "manual"

    def to_dict(self):
        return {
            "label": self.label,
            "priority": self.priority,
            "source": self.source,
            "key_source": self.key_source,
            "access_token": f"tok-{self.label}",
            "last_status": "ok",
            "request_count": 0,
        }


class _FakePool:
    def __init__(self, entries):
        self._entries = entries

    def entries(self):
        return list(self._entries)


def _write_store(path: Path, entries, token_suffix=""):
    path.write_text(json.dumps({
        "version": 1,
        "active_provider": "opencode-go",
        "providers": {},
        "credential_pool": {"opencode-go": entries},
        "updated_at": "2026-12-10T00:00:00+00:00",
    }), encoding="utf-8")
    if token_suffix:
        data = json.loads(path.read_text())
        for entry in data["credential_pool"]["opencode-go"]:
            entry["access_token"] = entry.get("access_token", "") + token_suffix
            entry["expires_at"] = 1234567890
        path.write_text(json.dumps(data), encoding="utf-8")


def _install_fake_agent(monkeypatch, store_path, counter):
    """Stub load_pool: reads the store and sorts by priority, like the real one."""

    def _fake_load_pool(provider):
        counter["calls"] += 1
        data = json.loads(store_path.read_text())
        entries = data.get("credential_pool", {}).get(provider, [])
        ordered = sorted(entries, key=lambda e: e.get("priority", 0))
        return _FakePool([_FakeEntry(e["label"], e.get("priority", 0)) for e in ordered])

    fake_cp = types.ModuleType("agent.credential_pool")
    fake_cp.load_pool = _fake_load_pool
    if "agent" not in sys.modules:
        fake_agent = types.ModuleType("agent")
        fake_agent.__path__ = []
        monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.credential_pool", fake_cp)


def test_priority_change_busts_pool_cache(monkeypatch, tmp_path):
    store = tmp_path / "auth.json"
    _write_store(store, [
        {"id": "aaa", "label": "api-key-2", "priority": 0, "auth_type": "api_key",
         "access_token": "tok-2", "source": "manual"},
        {"id": "bbb", "label": "api-key-3", "priority": 1, "auth_type": "api_key",
         "access_token": "tok-3", "source": "manual"},
    ])
    counter = {"calls": 0}
    config._CREDENTIAL_POOL_CACHE.clear()
    config._CREDENTIAL_POOL_FP.clear()
    monkeypatch.setattr(config, "_get_auth_store_path", lambda: store)
    monkeypatch.setattr(config, "_resolve_provider_alias", lambda p: p)
    monkeypatch.setattr(config, "_credential_pool_profile_tag", lambda: str(store))
    _install_fake_agent(monkeypatch, store, counter)

    first = config._pool_entry_payloads("opencode-go")
    assert [p["label"] for p in first] == ["api-key-2", "api-key-3"]

    # `hermes auth priority opencode-go api-key-3 0`: priorities swap on disk.
    _write_store(store, [
        {"id": "aaa", "label": "api-key-2", "priority": 1, "auth_type": "api_key",
         "access_token": "tok-2", "source": "manual"},
        {"id": "bbb", "label": "api-key-3", "priority": 0, "auth_type": "api_key",
         "access_token": "tok-3", "source": "manual"},
    ])

    second = config._pool_entry_payloads("opencode-go")
    assert [p["label"] for p in second] == ["api-key-3", "api-key-2"], (
        "a priority change must reach the caller without waiting out the 24h TTL"
    )
    assert counter["calls"] == 2


def test_token_refresh_does_not_bust_pool_cache(monkeypatch, tmp_path):
    store = tmp_path / "auth.json"
    _write_store(store, [
        {"id": "bbb", "label": "api-key-3", "priority": 0, "auth_type": "api_key",
         "access_token": "tok-3", "source": "manual"},
    ])
    counter = {"calls": 0}
    config._CREDENTIAL_POOL_CACHE.clear()
    config._CREDENTIAL_POOL_FP.clear()
    monkeypatch.setattr(config, "_get_auth_store_path", lambda: store)
    monkeypatch.setattr(config, "_resolve_provider_alias", lambda p: p)
    monkeypatch.setattr(config, "_credential_pool_profile_tag", lambda: str(store))
    _install_fake_agent(monkeypatch, store, counter)

    config._pool_entry_payloads("opencode-go")
    assert counter["calls"] == 1

    # The ~14-minute token refresh: new token, new expiry, new updated_at.
    _write_store(store, [
        {"id": "bbb", "label": "api-key-3", "priority": 0, "auth_type": "api_key",
         "access_token": "tok-3", "source": "manual"},
    ], token_suffix="-rotated")

    config._pool_entry_payloads("opencode-go")
    assert counter["calls"] == 1, (
        "token churn must not invalidate the pool cache — that would make it dead"
    )
