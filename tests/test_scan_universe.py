from unittest.mock import patch

import main
import pandas as pd


class _FakeFuture:
    def result(self):
        return None


class _FakeExecutor:
    def __init__(self, *args, **kwargs):
        self.submitted = []

    def __enter__(self):
        main._test_executor = self
        return self

    def __exit__(self, *args):
        return False

    def submit(self, fn, symbol, *args):
        self.submitted.append(symbol)
        return _FakeFuture()


def _run_with_positions(monkeypatch, scanned, positions):
    monkeypatch.setattr(main, "screen_symbols_detailed", lambda: (scanned, {}))
    monkeypatch.setattr(main.SETTINGS, "USE_SCREENER", True)
    monkeypatch.setattr(main, "get_request_stats", lambda: {})
    monkeypatch.setattr(main, "ThreadPoolExecutor", _FakeExecutor)
    monkeypatch.setattr(main, "as_completed", lambda futures: list(futures))
    monkeypatch.setattr(main, "_gate_candidates", lambda candidates: [])
    monkeypatch.setattr(main.state, "get_open_positions_summary", lambda: positions)
    monkeypatch.setattr(main.SETTINGS, "USE_WHALE_ALERT", False)
    main.run_once()
    return main._test_executor.submitted


def test_open_positions_are_added_once_and_existing_symbols_are_not_duplicated(monkeypatch):
    submitted = _run_with_positions(monkeypatch, ["BTCUSDT", "ETHUSDT"], {"ETHUSDT": {}, "XUSDT": {}})
    assert submitted == ["BTCUSDT", "ETHUSDT", "XUSDT"]


def test_no_open_positions_preserves_screened_universe(monkeypatch):
    submitted = _run_with_positions(monkeypatch, ["BTCUSDT"], {})
    assert submitted == ["BTCUSDT"]


def test_open_positions_are_added_when_screener_returns_empty(monkeypatch):
    submitted = _run_with_positions(monkeypatch, [], {"XUSDT": {}})
    assert submitted == ["XUSDT"]


def test_added_open_position_takes_existing_management_branch_without_new_entry(monkeypatch):
    frame = pd.DataFrame({
        "open_time": pd.date_range("2026-01-01", periods=501, freq="15min"),
        "high": [101.0] * 501,
        "low": [99.0] * 501,
        "close": [100.0] * 501,
        "volume": [1.0] * 501,
    })
    update = []
    monkeypatch.setattr(main, "get_klines", lambda symbol: frame)
    monkeypatch.setattr(main.state, "has_open", lambda symbol: True)
    monkeypatch.setattr(main.state, "update_on_bar", lambda *args, **kwargs: update.append(args))
    monkeypatch.setattr(main.SETTINGS, "USE_VOLUME_SPIKE", False)
    monkeypatch.setattr(main.SETTINGS, "USE_WHALE_ALERT", False)
    monkeypatch.setattr(main, "SweepEngine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("new entry path")))

    stats = main.ScanStats()
    main.process_symbol("XUSDT", stats)

    assert stats.scanned == 1
    assert len(update) == 1
