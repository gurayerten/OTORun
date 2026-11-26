from market_context_digest import format_market_context_digest, market_context_digest_due


def test_digest_summarizes_all_four_reports_and_limits_highlights():
    reports = {
        "oi": {
            "watchlist_size": 30, "measured_symbols": 29, "rising": 14,
            "rising_pct": 48.3, "falling": 15, "falling_pct": 51.7,
            "flat": 0, "snapshot_interval_min": 31.4,
            "quadrants": {"long_opening": 12, "short_opening": 2,
                          "short_closing": 10, "long_closing": 4},
            "top_increases": [{"symbol": name, "oi_change_pct": 2.0 - i / 10}
                               for i, name in enumerate(("QQQUSDT", "NVDAUSDT", "PEPEUSDT", "OTHER"))],
            "top_decreases": [{"symbol": "XAUUSDT", "oi_change_pct": -2.5}],
            "direction": "genişlik artıyor",
        },
        "funding": {
            "median_funding": 0.00001, "mean_funding": -0.00001,
            "direction": "sabit", "extreme_pos_cnt": 3, "extreme_neg_cnt": 17,
            "extreme_thresh_pct": 0.05, "total_symbols": 900,
            "top_pos": [{"symbol": "BULLAUSDT", "rate": 0.0026}],
            "top_neg": [{"symbol": "MOVEUSDT", "rate": -0.0072}],
        },
        "volume": {
            "total_quote_volume": 57_650_000_000, "majors": ["BTCUSDT", "ETHUSDT"],
            "majors_share": 32.12, "direction": "artıyor", "top_n": 10,
            "concentration": 66.07, "advancers_cnt": 694, "decliners_cnt": 69,
            "advancers_ratio": 90.6, "vwap_change": 7.35,
            "top_rows": [{"symbol": "BTCUSDT", "quote_volume": 12_000_000_000}],
        },
        "sentiment": {
            "watchlist_size": 12,
            "averages": {"global_account": 2.961, "taker": 1.276},
            "trends": {"global_account": "sabit", "taker": "artıyor"},
            "metric_counts": {"global_account": 12, "taker": 12},
            "long_share_averages": {"global_account": 70.8},
            "divergences": [{"symbol": "SPCXUSDT", "difference_pp": 54.3}],
        },
    }

    message = format_market_context_digest(reports, top_n=3)

    assert "PİYASA DURUM ÖZETİ" in message
    assert "OI genişliği" in message
    assert "Funding · piyasa geneli" in message
    assert "Hacim ve piyasa genişliği" in message
    assert "Pozisyonlanma" in message
    assert "BULLAUSDT +%0.26" in message
    assert "SPCXUSDT 54 yüzde puan" in message
    assert "OTHER" not in message
    assert "tek başına alım/satım sinyali değildir" in message


def test_digest_is_empty_without_any_updated_report():
    assert format_market_context_digest({}) == ""


def test_digest_waits_for_configured_interval_and_requires_a_change():
    assert not market_context_digest_due(True, 1000, 1000 + 59 * 60, 60)
    assert market_context_digest_due(True, 1000, 1000 + 60 * 60, 60)
    assert not market_context_digest_due(False, 1000, 1000 + 60 * 60, 60)
