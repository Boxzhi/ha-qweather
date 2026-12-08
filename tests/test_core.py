"""Offline regression: no actual requests or credentials."""
import asyncio
import base64
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sys
import types

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption

package = types.ModuleType("qweather_service")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/qweather_service")]
sys.modules.setdefault("qweather_service", package)

from qweather_service.auth import JWT, normalize_host
from qweather_service.budget import Budget, BudgetExceeded
from qweather_service.client import Client
from qweather_service.models import observation, daily, active_alerts, history, locations, coords

NOW = datetime(2026, 12, 8, 7, 49, tzinfo=timezone.utc)


def config():
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    return {"api_host": "example.region.qweatherapi.com", "developer_id": "QTEST12345",
            "project_id": "PROJECT123", "credential_id": "KEY123", "private_key": pem}


@pytest.mark.parametrize("host", ["http://a.qweatherapi.com", "a.qweatherapi.com.evil.net",
                                   "https://user@a.qweatherapi.com", "a.qweatherapi.com:443",
                                   "a.qweatherapi.com/path", "qweatherapi.com"])
def test_host_rejects(host):
    with pytest.raises(ValueError):
        normalize_host(host)


def test_jwt():
    now = [10000]
    jwt = JWT(config(), clock=lambda: now[0])
    token = jwt.token()
    a, b, sig = token.split(".")
    decode = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))
    assert json.loads(decode(a)) == {"alg": "EdDSA", "kid": "KEY123"}
    claims = json.loads(decode(b))
    assert claims == {"iss": "QTEST12345", "sub": "PROJECT123", "iat": 9970, "exp": 10900}
    jwt._key.public_key().verify(decode(sig), (a + "." + b).encode())
    assert jwt.token() == token
    now[0] += 850
    assert jwt.token() != token
    assert normalize_host("https://A.b.qweatherapi.com/") == "a.b.qweatherapi.com"


class Store:
    def __init__(self): self.data = None
    async def async_save(self, value): self.data = dict(value)


def test_budget():
    async def run():
        store = Store()
        clock = [NOW]
        budget = Budget(store, {"month": "2026-12", "count": 44999}, lambda: clock[0])
        await budget.reserve()
        with pytest.raises(BudgetExceeded): await budget.reserve()
        restored = Budget(store, store.data, lambda: clock[0])
        assert restored.count() == 45000
        clock[0] = datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc)
        await restored.reserve()
        assert restored.count() == 1
    asyncio.run(run())


def test_optional_limit():
    async def run():
        budget = Budget(Store(), {"month": "2026-12", "count": 40000}, lambda: NOW)
        with pytest.raises(BudgetExceeded): await budget.reserve(True)
        await budget.reserve()
        assert budget.count() == 40001
    asyncio.run(run())


def test_storage_fail_closed():
    class BadStore:
        async def async_save(self, value): raise OSError("failed")
    async def run():
        budget = Budget(BadStore(), clock=lambda: NOW)
        with pytest.raises(OSError): await budget.reserve()
        assert budget.count() == 0
    asyncio.run(run())


def test_units():
    row = {"validTime": NOW.isoformat(), "temperature": {"value": 8.36}, "humidity": .9,
           "wind": {"speed": {"value": 5}, "direction": {"degree": 359}},
           "visibility": {"value": 9070}, "precipitation": {"probability": .08},
           "condition": {"code": "501", "text": "雾"}}
    r = observation(row)
    assert r["humidity"] == 90 and r["wind_speed"] == 18 and r["visibility"] == 9.07
    assert r["precipitation_probability"] == 8 and r["condition"] == "fog"
    assert observation({})["temperature"] is None
    assert observation({"humidity": 90})["humidity"] is None


def test_day_night_intervals():
    r = daily({"daytime": {"precipitation": {"probability": .08, "amount": {"value": 1.38}}},
               "nighttime": {"precipitation": {"probability": .45}}})
    assert r["daytime_probability"] == 8 and r["nighttime_probability"] == 45
    assert "precipitation_probability" not in r and "precipitation" not in r


def test_alert_update_and_expiration():
    r = active_alerts({"alerts": [{"id": "old"}, {"id": "new", "messageType": {"code": "update", "supersedes": ["old"]}},
                                  {"id": "expired", "expireTime": (NOW-timedelta(seconds=1)).isoformat()},
                                  {"id": "cancel", "messageType": {"code": "cancel", "supersedes": ["other"]}},
                                  {"id": "other"}, {"id": "new"}]}, NOW)
    assert [x["id"] for x in r] == ["new"]


def test_locations():
    r = locations({"location": [{"id": "1", "name": "临川", "adm1": "江西省", "adm2": "抚州",
                                 "country": "中国", "lat": "27.9351", "lon": "116.31193"},
                                {"id": "1"}, {"id": "2", "lat": "bad", "lon": "1"}]})
    assert len(r) == 1 and r[0]["label"] == "中国 · 江西省 · 抚州 · 临川"
    with pytest.raises(ValueError): coords(float("nan"), 1)


def test_history_quality():
    data = {"weatherDaily": {"date": "2026-12-07", "tempMax": "31", "tempMin": "13"},
            "weatherHourly": [{"temp": str(13 + i % 8)} for i in range(24)]}
    assert not history(data, "2026-12-07")["consistent"]
    data["weatherDaily"]["tempMax"] = "20"
    assert history(data, "2026-12-07")["consistent"]


class Response:
    def __init__(self, body, status=200): self.body, self.status = body, status
    async def __aenter__(self): return self
    async def __aexit__(self, *args): return None
    async def json(self, **kwargs): return self.body


class Session:
    def __init__(self, charges=0):
        self.calls = []
        self.charges = charges
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if "/finance/" in url:
            return Response({"asOf": NOW.isoformat(), "accruedCharges": {"thisMonth": self.charges}})
        if "/current/" in url:
            return Response({"validTime": NOW.isoformat(), "temperature": {"value": 4.29},
                             "condition": {"code": "305"}})
        if "/minutely/" in url:
            return Response({"code": "200", "updateTime": (NOW-timedelta(minutes=99)).isoformat(),
                             "summary": "10 minutes"})
        if "/geo/" in url:
            return Response({"code": "200", "location": [{"id": "other", "name": "wrong", "lat": 1, "lon": 2}]})
        return Response({}, 404)


def test_shared_cache_and_quota():
    async def run():
        session = Session()
        budget = Budget(Store(), clock=lambda: NOW)
        client = Client(session, config(), budget, clock=lambda: NOW)
        a, b = await asyncio.gather(client.weather(32.05839,118.62531, ["current"]),
                                     client.weather(32.0584,118.6253, ["current"]))
        assert a == b and a["data"]["current"]["temperature"] == 4.29
        assert budget.count() == 2 and len(session.calls) == 2
        assert all(not kw["allow_redirects"] for _, kw in session.calls)
        assert all(kw["headers"]["Authorization"].startswith("Bearer ") for _, kw in session.calls)
        r = await client.weather(32,118, ["minutely"])
        assert r["errors"]["minutely"] == "stale_minutely"
        r = await client.weather(32,118, ["history"], "other", "2026-12-07")
        assert r["errors"]["history"] == "history_location_mismatch"
        assert not any("/historical/" in url for url, _ in session.calls)
    asyncio.run(run())


def test_positive_charges_block_weather():
    async def run():
        session = Session(charges=.01)
        budget = Budget(Store(), clock=lambda: NOW)
        client = Client(session, config(), budget, clock=lambda: NOW)
        r = await client.weather(32,118, ["current"])
        assert r["errors"]["current"] == "finance_guard"
        assert len(session.calls) == 1
    asyncio.run(run())


def test_budget_live_listener():
    async def run():
        store = Store()
        budget = Budget(store, clock=lambda: NOW)
        values = []
        remove = budget.subscribe(lambda: values.append(budget.count()))
        await budget.reserve()
        await budget.reserve()
        remove()
        await budget.reserve()
        assert values == [1, 2] and store.data["count"] == 3
    asyncio.run(run())


def test_minutely_reason_and_stale_summary():
    from qweather_service.models import minutely_data
    raw = {"updateTime": (NOW-timedelta(minutes=9)).isoformat(), "summary": "10分钟后下雨",
           "minutely": [{"fxTime": (NOW+timedelta(minutes=5)).isoformat(), "precip": "0.2"}]}
    value, info = minutely_data(raw, NOW)
    assert value["summary"] is None and info["summary_status"] == "summary_outdated"
    assert info["age_seconds"] == 540 and info["future_point_count"] == 1
    raw["updateTime"] = NOW.isoformat()
    assert minutely_data(raw, NOW)[0]["summary"] == "10分钟后下雨"
    raw["updateTime"] = (NOW-timedelta(minutes=99)).isoformat()
    value, info = minutely_data(raw, NOW)
    assert value is None and info["summary_status"] == "stale_minutely"


def test_alert_projection_and_effective_time():
    from qweather_service.models import alert_details
    data = {"id": "1", "headline": "大风蓝色预警", "eventType": {"name": "大风"},
            "color": {"code": "blue"}, "icon": "1006", "senderName": "气象台"}
    assert alert_details(data)["color"] == "blue"
    assert alert_details(data)["event"] == "大风"
    assert active_alerts({"alerts": [{**data, "effectiveTime": (NOW+timedelta(hours=1)).isoformat()}]}, NOW) == []


def test_compact_location_label():
    rows = locations({"location": [{"id": "1", "name": "临川", "adm1": "江西省",
        "adm2": "抚州", "country": "中国", "lat": "27.9351", "lon": "116.31193"}]})
    assert rows[0]["label"] == "中国 · 江西省 · 抚州 · 临川"
    assert rows[0]["display_label"] == "江西省 · 抚州 · 临川"
    assert rows[0]["administration"] == "江西省 · 抚州"
