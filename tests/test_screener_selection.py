import json
import time
from unittest.mock import patch

import pandas as pd

import exchange
import screener
from state_manager import StateManager
from state_manager import StateManager


def _daily(volumes):
    return pd.DataFrame({"volume": volumes})


def _row(symbol="AAAUSDT"):
    return {"symbol": symbol, "price_change_pct": 1.0, "base_volume": 30.0}


def test_stage2_keeps_recent_unshortlisted_history_and_uses_older_snapshot(tmp_path):
    now = time.time()
    old = {"AAAUSDT": {"oi": 100.0, "ts": now - 10}, "OTHERUSDT": {"oi": 7, "ts": now - 10}}
    with patch.object(screener, "_load_oi_history", return_value=old), \
         patch.object(screener, "_save_oi_history") as save, \
         patch.object(screener, "get_open_interest", return_value=120.0), \
         patch.object(screener, "get_daily_klines", return_value=_daily([10, 10, 10])):
        result = screener._stage2_enrich([_row()])

    assert result[0]["oi_change_pct"] == 20.0
    assert "OTHERUSDT" in save.call_args.args[0]
    assert save.call_args.args[0]["AAAUSDT"]["oi"] == 120.0


def test_stage2_preserves_old_record_and_returns_none_when_oi_fails():
    old_record = {"oi": 100.0, "ts": time.time()}
    with patch.object(screener, "_load_oi_history", return_value={"AAAUSDT": old_record}), \
         patch.object(screener, "_save_oi_history") as save, \
         patch.object(screener, "get_open_interest", side_effect=RuntimeError("offline")), \
         patch.object(screener, "get_daily_klines", return_value=_daily([10, 10])):
        result = screener._stage2_enrich([_row()])

    assert result[0]["oi_change_pct"] is None
    assert save.call_args.args[0]["AAAUSDT"] == old_record


def test_stage2_all_oi_failures_keep_history_and_old_float_format_is_dropped(tmp_path):
    history = {"AAAUSDT": 100.0, "OTHERUSDT": {"oi": 5.0, "ts": time.time()}}
    history_file = tmp_path / "oi_history.json"
    history_file.write_text(json.dumps(history))
    with patch.object(screener.SETTINGS, "SCREENER_OI_HISTORY_FILE", str(history_file)), \
         patch.object(screener, "_save_oi_history") as save, \
         patch.object(screener, "get_open_interest", side_effect=RuntimeError("offline")), \
         patch.object(screener, "get_daily_klines", return_value=_daily([10, 10])):
        result = screener._stage2_enrich([_row()])

    assert result[0]["oi_change_pct"] is None
    assert save.call_args.args[0] == {"OTHERUSDT": history["OTHERUSDT"]}


def test_oi_history_loads_utf8_symbol_names(tmp_path):
    history_file = tmp_path / "oi_history.json"
    history_file.write_text('{"\\u725b\\u6765USDT": {"oi": 1.0, "ts": 2}}', encoding="utf-8")
    with patch.object(screener.SETTINGS, "SCREENER_OI_HISTORY_FILE", str(history_file)):
        assert screener._load_oi_history() == {"\u725b\u6765USDT": {"oi": 1.0, "ts": 2}}


def test_stage2_rejects_stale_baseline_when_age_limit_is_enabled():
    history = {"AAAUSDT": {"oi": 100.0, "ts": time.time() - 1000}}
    with patch.object(screener, "_load_oi_history", return_value=history), \
         patch.object(screener, "_save_oi_history"), \
         patch.object(screener, "get_open_interest", return_value=110.0), \
         patch.object(screener, "get_daily_klines", return_value=_daily([10, 10])), \
         patch.object(screener.SETTINGS, "SCREENER_OI_MAX_AGE_SEC", 10):
        result = screener._stage2_enrich([_row()])
    assert result[0]["oi_change_pct"] is None


def test_norm_handles_missing_values_and_rank_ties_without_outlier_compression():
    assert screener._norm([None, 4.0]) == [0.5, 0.5]
    assert screener._norm([None, None]) == [0.5, 0.5]
    assert screener._norm([3.0, 3.0]) == [0.5, 0.5]
    with patch.object(screener.SETTINGS, "SCREENER_RANK_NORMALIZE", True):
        normalized = screener._norm([1.0, 1.0, 2.0, 10000.0])
    assert normalized == [1 / 6, 1 / 6, 2 / 3, 1.0]


def test_shortlist_size_one_keeps_at_least_one_candidate():
    tickers = [{"symbol": "AAAUSDT", "quoteVolume": "10", "priceChangePercent": "1", "volume": "2"}]
    with patch.object(screener, "get_24hr_tickers", return_value=tickers), \
         patch.object(screener.SETTINGS, "SCREENER_MIN_QUOTE_VOLUME", 1), \
         patch.object(screener.SETTINGS, "SCREENER_SHORTLIST_SIZE", 1):
        assert screener._stage1_shortlist(["AAAUSDT"])[0]["symbol"] == "AAAUSDT"


def test_volume_surge_sources_use_daily_partial_or_ticker_without_extra_ticker_call():
    rows = [_row()]
    history = {}
    with patch.object(screener, "_load_oi_history", return_value=history), \
         patch.object(screener, "_save_oi_history"), \
         patch.object(screener, "get_open_interest", return_value=10.0), \
         patch.object(screener, "get_daily_klines", return_value=_daily([10, 20, 30])), \
         patch.object(screener.SETTINGS, "SCREENER_VOLUME_SURGE_SOURCE", "daily_partial"), \
         patch.object(screener.SETTINGS, "SCREENER_MIN_BASELINE_DAYS", 0):
        daily_result = screener._stage2_enrich([dict(rows[0])])
    assert daily_result[0]["volume_surge"] == 2.0

    with patch.object(screener, "_load_oi_history", return_value=history), \
         patch.object(screener, "_save_oi_history"), \
         patch.object(screener, "get_open_interest", return_value=10.0), \
         patch.object(screener, "get_daily_klines", return_value=_daily([10, 20, 30])), \
         patch.object(screener, "get_24hr_tickers") as ticker_call, \
         patch.object(screener.SETTINGS, "SCREENER_VOLUME_SURGE_SOURCE", "ticker_24h"), \
         patch.object(screener.SETTINGS, "SCREENER_MIN_BASELINE_DAYS", 0):
        ticker_result = screener._stage2_enrich([dict(rows[0])])
    assert ticker_result[0]["volume_surge"] == 2.0
    ticker_call.assert_not_called()


def test_default_normalization_preserves_legacy_score_order_when_values_exist():
    rows = [
        {"symbol": "A", "price_change_pct": 1.0, "volume_surge": 1.0, "oi_change_pct": 2.0},
        {"symbol": "B", "price_change_pct": 3.0, "volume_surge": 3.0, "oi_change_pct": 1.0},
        {"symbol": "C", "price_change_pct": 2.0, "volume_surge": 2.0, "oi_change_pct": 3.0},
    ]
    with patch.object(screener.SETTINGS, "SCREENER_RANK_NORMALIZE", False):
        ranked = screener._stage3_rank(rows)
    assert [row["symbol"] for row in ranked] == ["B", "C", "A"]


def test_get_trading_symbols_supports_unbounded_limit_and_config_default():
    payload = {"symbols": [
        {"symbol": "AAAUSDT", "quoteAsset": "USDT", "contractType": "PERPETUAL", "status": "TRADING"},
        {"symbol": "BTCDOMUSDT", "quoteAsset": "USDT", "contractType": "PERPETUAL", "status": "TRADING"},
    ]}
    with patch.object(exchange, "get_exchange_info", return_value=payload), \
         patch.object(exchange, "get_24hr_tickers", return_value=[]), \
         patch.object(exchange.SETTINGS, "MAX_SYMBOLS", 1):
        assert exchange.get_trading_symbols(limit=None) == ["AAAUSDT"]
        assert exchange.get_trading_symbols() == ["AAAUSDT"]


def test_get_trading_symbols_applies_listing_age_and_underlying_filters():
    now_ms = int(time.time() * 1000)
    payload = {"symbols": [
        {"symbol": "NEWUSDT", "quoteAsset": "USDT", "contractType": "PERPETUAL", "status": "TRADING",
         "onboardDate": now_ms - 2 * 86_400_000, "underlyingType": "COIN"},
        {"symbol": "OLDUSDT", "quoteAsset": "USDT", "contractType": "PERPETUAL", "status": "TRADING",
         "onboardDate": now_ms - 30 * 86_400_000, "underlyingType": "COIN"},
        {"symbol": "OTHERUSDT", "quoteAsset": "USDT", "contractType": "PERPETUAL", "status": "TRADING",
         "onboardDate": now_ms - 30 * 86_400_000, "underlyingType": "TOKEN"},
    ]}
    with patch.object(exchange, "get_exchange_info", return_value=payload), \
         patch.object(exchange.SETTINGS, "UNIVERSE_MIN_LISTING_DAYS", 7), \
         patch.object(exchange.SETTINGS, "UNIVERSE_ALLOWED_UNDERLYING_TYPES", ("COIN",)):
        assert exchange.get_trading_symbols(limit=None) == ["OLDUSDT"]


def test_exchange_info_uses_ttl_cache_and_returns_independent_data():
    with patch.object(exchange, "_EXCHANGE_INFO_CACHE", None), \
         patch.object(exchange, "_EXCHANGE_INFO_CACHE_EXPIRES", 0.0), \
         patch.object(exchange.SETTINGS, "EXCHANGE_INFO_TTL_SEC", 60), \
         patch.object(exchange, "_get", return_value={"symbols": []}) as fetch:
        first = exchange.get_exchange_info()
        first["symbols"].append({"symbol": "MUTATED"})
        second = exchange.get_exchange_info()
    assert second == {"symbols": []}
    fetch.assert_called_once_with("/fapi/v1/exchangeInfo")


def test_detailed_screening_returns_metadata_and_list_wrapper():
    ranked = [{
        "symbol": "AAAUSDT", "composite_score": 0.75, "volume_surge": 2.0,
        "oi_change_pct": None, "price_change_pct": 3.0, "base_volume": 50.0,
        "quote_volume": 5000.0,
    }]
    with patch.object(screener, "get_trading_symbols", return_value=["AAAUSDT"]), \
         patch.object(screener, "_stage1_shortlist", return_value=[]), \
         patch.object(screener, "_stage2_enrich", return_value=[]), \
         patch.object(screener, "_stage3_rank", return_value=ranked), \
         patch.object(screener.SETTINGS, "SCREENER_FINAL_COUNT", 1), \
         patch.object(screener.SETTINGS, "SCREENER_ALWAYS_INCLUDE", ()):
        symbols, details = screener.screen_symbols_detailed(verbose=False)
        wrapped = screener.screen_symbols(verbose=False)
    assert symbols == ["AAAUSDT"]
    assert wrapped == symbols
    assert details["AAAUSDT"] == {
        "rank": 1, "composite_score": 0.75, "volume_surge": 2.0,
        "oi_change_pct": None, "price_change_pct": 3.0,
        "base_volume": 50.0, "quote_volume": 5000.0,
    }


def test_signal_history_adds_screener_data_only_when_provided():
    manager = StateManager.__new__(StateManager)
    manager.signal_log = []
    manager._extract_indicators = lambda setup: {}
    plan = type("Plan", (), {
        "direction": 1, "entry": 1.0, "sl": 0.9, "tp1": 1.1, "tp2": 1.2, "tp3": 1.3,
    })()
    details = {"rank": 1, "composite_score": 0.7}

    manager._log_signal_context("AAAUSDT", plan, 80.0, "bar", None, screener=details)
    manager._log_signal_context("BBBUSDT", plan, 70.0, "bar", None)

    assert manager.signal_log[0]["screener"] == details
    assert "screener" not in manager.signal_log[1]
