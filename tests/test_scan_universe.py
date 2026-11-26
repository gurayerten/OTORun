from unittest.mock import patch

import main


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
