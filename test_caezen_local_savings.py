"""Tests for the Local AI displays: the savings meter in the usage popover (ledger window totals, the conservative
price, the bridge method) and the Local (free) row's data on the Agents page. Invented data and fake settings only;
nothing touches the network or runs claude."""
from datetime import datetime, timedelta, timezone

import pytest

import caezen_local_config as cfg
import caezen_local_ledger as ledger
import caezen_local_savings as savings
from caezen_app import Api
from caezen_data import Snapshot
from caezen_prices import PRICES, cheapest_row
from caezen_usage import UsageMonitor

NOW_DT = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
NOW = int(NOW_DT.timestamp() * 1000)
DAY = 86_400_000


def _api(tmp, config=None):
    api = Api(snapshot_loader=lambda: Snapshot(), projects_loader=lambda: [], assign_path=tmp / "assign.json",
              now_ms=lambda: NOW, memory_root=tmp / "projects", home_dir=tmp,
              usage_monitor=UsageMonitor(read_token=lambda: "x", fetch=lambda t: (500, None), now_ms=lambda: NOW))
    api._lai_config = lambda: config or cfg.LocalConfig()
    return api


def _record(data, when, tin=1000, tout=200, ok=True, tool="local_summarise"):
    ledger.record(tool, "ollama", "m", tin, tout, 4000, 900, ok, data, when)


def test_cheapest_row_is_the_lowest_priced_row():
    name, price = cheapest_row()
    assert all(price["in"] + price["out"] <= p["in"] + p["out"] for p in PRICES.values())
    assert PRICES[name] is price


def test_window_totals_counts_successful_calls_inside_the_window_only(tmp_path):
    _record(tmp_path, NOW_DT - timedelta(hours=1))
    _record(tmp_path, NOW_DT - timedelta(hours=2), tin=500, tout=100)
    _record(tmp_path, NOW_DT - timedelta(hours=1), ok=False)  # a failed call is not counted
    _record(tmp_path, NOW_DT - timedelta(days=3))  # outside a 1-day window
    t = ledger.window_totals(NOW - DAY, NOW, tmp_path)
    assert (t["any"], t["calls"], t["input_tokens"], t["output_tokens"]) == (True, 2, 1500, 300)


def test_window_totals_reads_old_lines_without_token_fields_and_skips_junk(tmp_path):
    path = ledger.ledger_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text('{"t":"2026-11-17T11:00:00Z","tool":"x","ok":true}\nnot json\n{"t":"bad","ok":true}\n'
                    '{"t":"2026-11-17T11:30:00Z","ok":true,"in":"7","out":null}\n', encoding="utf-8")
    t = ledger.window_totals(NOW - DAY, NOW, tmp_path)
    assert (t["calls"], t["input_tokens"], t["output_tokens"]) == (2, 7, 0)


def test_window_totals_of_an_empty_ledger(tmp_path):
    assert ledger.window_totals(0, NOW, tmp_path) == {"any": False, "calls": 0, "input_tokens": 0, "output_tokens": 0}


def test_meter_prices_tokens_at_the_cheapest_row_and_picks_up_new_lines(tmp_path):
    _record(tmp_path, NOW_DT - timedelta(hours=1), tin=2_000_000, tout=1_000_000)
    m = savings.meter(NOW - DAY, NOW, "this", tmp_path)
    _, price = cheapest_row()
    assert m["show"] is True and m["calls"] == 1 and (m["input_tokens"], m["output_tokens"]) == (2_000_000, 1_000_000)
    assert m["saved_usd"] == pytest.approx(2 * price["in"] + price["out"])
    _record(tmp_path, NOW_DT - timedelta(minutes=5), tin=0, tout=0)  # the cache sees the file change
    assert savings.meter(NOW - DAY, NOW, "this", tmp_path)["calls"] == 2


def test_meter_is_hidden_only_when_the_ledger_is_empty_and_local_ai_is_off(tmp_path):
    assert savings.meter(0, NOW, "off", tmp_path)["show"] is False
    assert savings.meter(0, NOW, "this", tmp_path)["show"] is True  # on, nothing yet: the meter says so
    _record(tmp_path, NOW_DT - timedelta(days=90))
    assert savings.meter(NOW - DAY, NOW, "off", tmp_path)["show"] is True  # history keeps it visible


def test_bridge_local_savings_uses_the_popover_window(tmp_path, monkeypatch):
    import caezen_data
    monkeypatch.setattr(caezen_data, "DATA_DIR", tmp_path)
    _record(tmp_path, NOW_DT - timedelta(minutes=30))  # inside Today in any time zone
    _record(tmp_path, NOW_DT - timedelta(days=10))
    api = _api(tmp_path, cfg.LocalConfig(mode="this"))
    assert api.local_savings("today")["calls"] == 1
    month = api.local_savings("30d")
    assert month["ok"] is True and month["calls"] == 2 and month["label"] == "Last 30 days"
    assert api.local_savings("fortnight") == {"ok": False, "message": "Unknown usage window.", "show": False}


def test_agents_local_row_reports_the_last_known_state_without_asking_claude(tmp_path):
    config = cfg.LocalConfig(mode="other", engine="openai", url="http://user:pw@10.0.0.5:1234/",
                             models=(("summarise", "tiny:1b"), ("extract", "")))
    api = _api(tmp_path, config)
    row = api.get_agents()["local"]
    assert row["mode"] == "other" and row["engine"] == "openai"
    assert row["address"] == "http://10.0.0.5:1234"  # no password shown
    assert row["models"]["summarise"] == "tiny:1b" and row["models"]["draft"] == ""
    assert row["registered"] is None  # not checked
    api._lai_registered = True
    assert api.get_agents()["local"]["registered"] is True


def test_agents_page_data_has_the_local_row_with_no_tier_script(tmp_path):
    data = _api(tmp_path).get_agents()  # no set-tier.ps1 in this home
    assert data["ok"] is True and data["ladder"] == [] and data["local"]["mode"] == "off"


def test_cheapest_row_ignores_rows_without_a_positive_price(monkeypatch):
    import caezen_prices
    monkeypatch.setitem(caezen_prices.PRICES, "broken", {"in": 0, "out": 0, "cw": 0, "cr": 0})
    assert cheapest_row()[0] != "broken"


def test_window_totals_counts_the_rotated_file_and_survives_an_infinite_token_field(tmp_path):
    path = ledger.ledger_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.with_name("ledger.1.jsonl").write_text('{"t":"2026-11-17T10:00:00Z","ok":true,"in":100,"out":10}\n', encoding="utf-8")
    path.write_text('{"t":"2026-11-17T11:00:00Z","ok":true,"in":1e999,"out":5}\n', encoding="utf-8")
    t = ledger.window_totals(NOW - DAY, NOW, tmp_path)
    assert (t["calls"], t["input_tokens"], t["output_tokens"]) == (2, 100, 15)
