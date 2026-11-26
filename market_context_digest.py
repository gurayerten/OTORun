"""Piyasa geneli raporlarını tek ve okunabilir bir özette birleştirir."""

from config import SETTINGS


def market_context_digest_due(pending, last_sent, now, interval_min=None):
    interval = interval_min if interval_min is not None else getattr(
        SETTINGS, "MARKET_CONTEXT_DIGEST_INTERVAL_MIN", 60
    )
    return bool(pending) and now - last_sent >= max(1, int(interval)) * 60


def _number(value, digits=1, signed=False):
    if value is None:
        return "veri yok"
    return f"{value:+,.{digits}f}" if signed else f"{value:,.{digits}f}"


def _usd(value):
    if value >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"
    if value >= 1_000_000:
        return f"${value / 1_000_000:.1f}M"
    return f"${value:,.0f}"


def _top_changes(rows, field, sign, top_n, multiplier=1):
    return ", ".join(
        f"{row['symbol']} {sign}%{abs(row[field]) * multiplier:.2f}"
        for row in rows[:top_n]
    ) or "öne çıkan yok"


def format_market_context_digest(reports, top_n=None):
    """Mevcut piyasa raporlarından kısa, birleşik bir Telegram mesajı üretir."""
    if not reports:
        return ""
    top_n = max(1, int(top_n if top_n is not None else
                       getattr(SETTINGS, "MARKET_CONTEXT_DIGEST_TOP_N", 3)))
    lines = ["🧭 PİYASA DURUM ÖZETİ", ""]

    oi = reports.get("oi")
    if oi:
        measured = oi.get("measured_symbols", 0)
        watchlist = oi.get("watchlist_size", 0)
        q = oi.get("quadrants", {})
        gap = oi.get("snapshot_interval_min")
        snapshot = f"; ölçümler arası ortalama {gap:.1f} dk" if gap is not None else ""
        lines.append(f"⚖️ OI genişliği · Top {watchlist}")
        lines.append(
            f"{oi.get('rising', 0)} artıyor (%{oi.get('rising_pct', 0):.1f}), "
            f"{oi.get('falling', 0)} azalıyor (%{oi.get('falling_pct', 0):.1f}), "
            f"{oi.get('flat', 0)} yatay; {measured}/{watchlist} sembol karşılaştırılabildi{snapshot}."
        )
        lines.append(
            f"Fiyatla birlikte pozisyon davranışı (proxy): "
            f"long açılışı {q.get('long_opening', 0)}, short açılışı {q.get('short_opening', 0)}, "
            f"short kapanışı {q.get('short_closing', 0)}, dağıtım {q.get('long_closing', 0)}."
        )
        lines.append(
            f"Artan OI: {_top_changes(oi.get('top_increases', []), 'oi_change_pct', '+', top_n)}. "
            f"Azalan OI: {_top_changes(oi.get('top_decreases', []), 'oi_change_pct', '-', top_n)}."
        )
        lines.append(f"Artan OI payı önceki ölçüme göre {oi.get('direction', 'veri yok')}.")
        if oi.get("stale"):
            lines.append("OI verisi güncellenemedi; son başarılı ölçüm gösteriliyor.")
        lines.append("")

    funding = reports.get("funding")
    if funding:
        total = funding.get("total_symbols", 0)
        lines.append("🌐 Funding · piyasa geneli")
        lines.append(
            f"Medyan %{_number(funding.get('median_funding', 0) * 100, 3, True)}; "
            f"ortalama %{_number(funding.get('mean_funding', 0) * 100, 3, True)} "
            f"({funding.get('direction', 'veri yok')}); eşik üstü +{funding.get('extreme_pos_cnt', 0)} / "
            f"-{funding.get('extreme_neg_cnt', 0)} sembol (±%{funding.get('extreme_thresh_pct', 0.05):.2f}), "
            f"toplam {total}."
        )
        lines.append(
            f"En pozitif: {_top_changes(funding.get('top_pos', []), 'rate', '+', top_n, 100)}. "
            f"En negatif: {_top_changes(funding.get('top_neg', []), 'rate', '-', top_n, 100)}."
        )
        lines.append("Funding pozitifte long tarafı, negatifte short tarafı ödeme yapar.")
        if funding.get("stale"):
            lines.append("Funding verisi güncellenemedi; son başarılı ölçüm gösteriliyor.")
        lines.append("")

    volume = reports.get("volume")
    if volume:
        lines.append("📊 Hacim ve piyasa genişliği · 24 saat")
        lines.append(
            f"Toplam hacim {_usd(volume.get('total_quote_volume', 0))}; "
            f"{'+'.join(volume.get('majors', []))} payı %{volume.get('majors_share', 0):.1f} "
            f"({volume.get('direction', 'veri yok')}); ilk {volume.get('top_n', 0)} sembolün payı "
            f"%{volume.get('concentration', 0):.1f}."
        )
        lines.append(
            f"Yükselen {volume.get('advancers_cnt', 0)}, düşen {volume.get('decliners_cnt', 0)} "
            f"(yükselen payı %{volume.get('advancers_ratio', 0):.1f}); "
            f"hacim ağırlıklı değişim {_number(volume.get('vwap_change', 0), 2, True)}%."
        )
        leaders = volume.get("top_rows", [])[:top_n]
        total_volume = volume.get("total_quote_volume", 0)
        leader_text = ", ".join(
            f"{row['symbol']} (%{row['quote_volume'] / total_volume * 100:.1f})"
            for row in leaders if total_volume > 0
        ) or "veri yok"
        lines.append("Hacim liderleri: " + leader_text + ".")
        if volume.get("stale"):
            lines.append("Hacim verisi güncellenemedi; son başarılı ölçüm gösteriliyor.")
        lines.append("")

    sentiment = reports.get("sentiment")
    if sentiment:
        labels = {
            "global_account": "Perakende hesap L/S",
            "top_account": "Büyük yatırımcı hesap L/S",
            "top_position": "Büyük yatırımcı pozisyon L/S",
            "taker": "Agresif alış/satış",
        }
        lines.append(f"🧭 Pozisyonlanma · Top {sentiment.get('watchlist_size', 0)}")
        for key, label in labels.items():
            value = sentiment.get("averages", {}).get(key)
            if value is None:
                continue
            count = sentiment.get("metric_counts", {}).get(key, 0)
            trend = sentiment.get("trends", {}).get(key, "veri yok")
            suffix = " long hesap" if key in ("global_account", "top_account") else " long pozisyon"
            long_share = sentiment.get("long_share_averages", {}).get(key)
            share_text = f"; ortalama{suffix} %{long_share:.0f}" if long_share is not None else ""
            lines.append(f"{label}: {value:.2f} ({trend}), {count}/{sentiment.get('watchlist_size', 0)} sembol{share_text}.")
        divergences = sentiment.get("divergences", [])[:top_n]
        if divergences:
            lines.append("Perakende / büyük yatırımcı farkı: " + "; ".join(
                f"{item['symbol']} {item['difference_pp']:.0f} yüzde puan"
                for item in divergences
            ) + ".")
        lines.append("")

    while lines and not lines[-1]:
        lines.pop()
    lines.extend(["", "Not: Göstergeler farklı evren ve zaman aralıklarını ölçer; proxy niteliğindedir, tek başına alım/satım sinyali değildir."])
    return "\n".join(lines)
