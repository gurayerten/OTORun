"""
Hangi pariteler taranacak sorusunun cevabı: hardcoded liste yerine her tarama
döngüsünde Binance'ın kendi verisinden dinamik bir kısa liste çıkarılır.

Üç sinyal kullanılır (CoinMarketCap'teki "trending / gainers / inflow" mantığının
borsa-içi karşılığı, ekstra API key gerektirmeden):

  1. Momentum     -> 24s fiyat değişim yüzdesinin mutlak değeri ("sıra yükselmesi")
  2. Hacim sıçraması -> bugünkü 24s hacim, son N günün ortalamasına oranla ne kadar
                        anormal ("aşırı hacim girişi")
  3. OI değişimi  -> açık pozisyon büyüklüğünün bir önceki tarama turuna göre artışı
                     ("içine gerçek para giren" en güvenilir sinyal — sadece fiyat
                     hareketi değil, pozisyon açılışı/yeni para girişini ölçer)

Aşamalı çalışır ki ağır olan adımlar (OI, günlük mum) sadece ön elemeyi geçen
küçük bir kısa listeye uygulansın, tüm evrene değil.
"""
import json
import os
import time

from config import SETTINGS
from exchange import get_24hr_tickers, get_trading_symbols, get_open_interest, get_daily_klines
from logger import get_logger
from state_manager import _save as _save_json

log = get_logger("screener")


def _load_oi_history():
    if not os.path.exists(SETTINGS.SCREENER_OI_HISTORY_FILE):
        log.debug("OI history dosyasi yok; ilk turda OI degisimi n/a olacak")
        return {}
    try:
        with open(SETTINGS.SCREENER_OI_HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log.warning(f"OI history JSON yükleme hatası: {e}. Boş geçmiş ile başlanıyor.")
        return {}


def _save_oi_history(data):
    path = SETTINGS.SCREENER_OI_HISTORY_FILE
    _save_json(path, data)


def _stage1_shortlist(valid_symbols):
    """Tek API çağrısıyla tüm evrenin 24s istatistiklerini al, likidite tabanını
    uygula, hacim ve momentumda öne çıkanların BİRLEŞİMİNİ (union) kısa listeye al."""
    tickers = get_24hr_tickers()
    valid_set = set(valid_symbols)

    rows = []
    for t in tickers:
        sym = t.get("symbol")
        if sym not in valid_set:
            continue
        try:
            qv = float(t.get("quoteVolume", 0))
            pct = float(t.get("priceChangePercent", 0))
            base_vol = float(t.get("volume", 0))
        except (TypeError, ValueError) as e:
            log.debug(f"Ticker sayisal alan parse hatasi ({sym}): {e}")
            continue
        if qv < SETTINGS.SCREENER_MIN_QUOTE_VOLUME:
            continue
        rows.append({"symbol": sym, "quote_volume": qv, "price_change_pct": pct, "base_volume": base_vol})

    if not rows:
        return []

    by_volume = sorted(rows, key=lambda r: r["quote_volume"], reverse=True)
    by_momentum = sorted(rows, key=lambda r: abs(r["price_change_pct"]), reverse=True)

    half = max(1, SETTINGS.SCREENER_SHORTLIST_SIZE // 2)
    shortlisted = {r["symbol"]: r for r in by_volume[:half]}
    for r in by_momentum[:half]:
        shortlisted.setdefault(r["symbol"], r)

    return list(shortlisted.values())


def _stage2_enrich(shortlist):
    """Kisa listedeki hacim ve acik pozisyon degisim verilerini tamamlar."""
    now = time.time()
    oi_history = _load_oi_history()
    keep = getattr(SETTINGS, "SCREENER_OI_HISTORY_KEEP_SEC", 86400)
    max_age = getattr(SETTINGS, "SCREENER_OI_MAX_AGE_SEC", 0)
    min_days = getattr(SETTINGS, "SCREENER_MIN_BASELINE_DAYS", 0)
    source = getattr(SETTINGS, "SCREENER_VOLUME_SURGE_SOURCE", "daily_partial")
    new_oi_history = {
        symbol: value for symbol, value in oi_history.items()
        if isinstance(value, dict) and now - value.get("ts", 0) <= keep
    }
    enriched = []
    oi_errors = 0
    vol_errors = 0

    for row in shortlist:
        sym = row["symbol"]
        volume_surge = None
        try:
            daily = get_daily_klines(sym, SETTINGS.SCREENER_VOLUME_BASELINE_DAYS + 1)
            if daily is not None and len(daily) >= max(2, min_days + 1):
                baseline = daily["volume"].iloc[:-1].mean()
                if baseline > 0:
                    use_ticker = source == "ticker_24h" and row.get("base_volume", 0) > 0
                    numerator = row["base_volume"] if use_ticker else daily["volume"].iloc[-1]
                    volume_surge = numerator / baseline
        except Exception as e:
            vol_errors += 1
            log.warning(f"Hacim sicrama hesaplanamadi: {sym}  {e}")

        oi_change_pct = None
        try:
            current_oi = get_open_interest(sym)
            previous = oi_history.get(sym)
            if isinstance(previous, dict) and previous.get("oi"):
                if max_age <= 0 or now - previous.get("ts", 0) <= max_age:
                    oi_change_pct = (current_oi - previous["oi"]) / previous["oi"] * 100
            new_oi_history[sym] = {"oi": current_oi, "ts": now}
        except Exception as e:
            oi_errors += 1
            log.warning(f"OI cekilemedi: {sym}  {e}")

        row["volume_surge"] = volume_surge
        row["oi_change_pct"] = oi_change_pct
        enriched.append(row)

    if oi_errors:
        log.warning(f"Uyari: {oi_errors}/{len(shortlist)} sembolde OI ekilemedi")
    if vol_errors:
        log.warning(f"  {vol_errors}/{len(shortlist)} sembolde hacim sicrama hesaplanamadi")

    _save_oi_history(new_oi_history)
    return enriched


def _norm(values):
    out = [0.5] * len(values)
    indices = [i for i, value in enumerate(values) if value is not None]
    if len(indices) < 2:
        return out
    if getattr(SETTINGS, "SCREENER_RANK_NORMALIZE", False):
        order = sorted(indices, key=lambda i: values[i])
        j = 0
        while j < len(order):
            k = j
            while k + 1 < len(order) and values[order[k + 1]] == values[order[j]]:
                k += 1
            rank = (j + k) / 2 / (len(order) - 1)
            for position in range(j, k + 1):
                out[order[position]] = rank
            j = k + 1
        return out
    low = min(values[i] for i in indices)
    high = max(values[i] for i in indices)
    if high - low < 1e-12:
        return out
    for i in indices:
        out[i] = (values[i] - low) / (high - low)
    return out


def _stage3_rank(enriched):
    if not enriched:
        return []
    momentum = [abs(r["price_change_pct"]) for r in enriched]
    vol_surge = [r["volume_surge"] for r in enriched]
    oi_change = [r["oi_change_pct"] for r in enriched]

    m_norm = _norm(momentum)
    v_norm = _norm(vol_surge)
    o_norm = _norm(oi_change)

    for r, m, v, o in zip(enriched, m_norm, v_norm, o_norm):
        r["composite_score"] = (
            SETTINGS.SCREENER_W_MOMENTUM * m
            + SETTINGS.SCREENER_W_VOLUME_SURGE * v
            + SETTINGS.SCREENER_W_OI_CHANGE * o
        )

    return sorted(enriched, key=lambda r: r["composite_score"], reverse=True)


def screen_symbols_detailed(verbose=True):
    """Tarama listesini ve seçilen sembollerin screener ölçümlerini döner."""
    universe = get_trading_symbols(limit=None)
    shortlist = _stage1_shortlist(universe)
    enriched = _stage2_enrich(shortlist)
    ranked = _stage3_rank(enriched)

    metadata = {
        row["symbol"]: {
            "rank": rank,
            "composite_score": row["composite_score"],
            "volume_surge": row["volume_surge"],
            "oi_change_pct": row["oi_change_pct"],
            "price_change_pct": row["price_change_pct"],
            "base_volume": row.get("base_volume"),
            "quote_volume": row["quote_volume"],
        }
        for rank, row in enumerate(ranked, start=1)
    }
    top = ranked[: SETTINGS.SCREENER_FINAL_COUNT]
    symbols = [row["symbol"] for row in top]
    for always in SETTINGS.SCREENER_ALWAYS_INCLUDE:
        if always in universe and always not in symbols:
            symbols.append(always)

    if verbose:
        log.info(f"Screener: {len(universe)} evrenden {len(shortlist)} on-eleme, {len(symbols)} parite secildi")
        for row in top[:10]:
            change = row["price_change_pct"]
            trend = "YUKARI" if change > 0 else "ASAGI" if change < 0 else "YATAY"
            oi = row["oi_change_pct"]
            surge = row["volume_surge"]
            oi_text = f"OI degisim%={oi:+.1f}" if oi is not None else "OI degisim%=yok"
            surge_text = f"{surge:.2f}" if surge is not None else "n/a"
            log.info(
                f"   {trend} {row['symbol']:<12} skor={row['composite_score']:.2f}  "
                f"degisim%={change:+.1f}  hacim_x={surge_text}  {oi_text}"
            )
    return symbols, metadata


def screen_symbols(verbose=True):
    """Geriye uyumlu liste arayüzü."""
    return screen_symbols_detailed(verbose)[0]
