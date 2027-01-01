from __future__ import annotations

import json
import math
import os
from typing import Any

import requests

from quant_data.config import get_settings


def send_telegram_message(
    message: str,
    parse_mode: str | None = None,
    disable_link_preview: bool = True,
) -> dict[str, Any] | None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print(
            "Warning: TELEGRAM_BOT_TOKEN 또는 TELEGRAM_CHAT_ID가 설정되지 않았습니다. "
            "Telegram 알림을 건너뜁니다."
        )
        return None

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    params: dict[str, str] = {"chat_id": chat_id, "text": message}
    if parse_mode:
        params["parse_mode"] = parse_mode
    if disable_link_preview:
        params["link_preview_options"] = json.dumps({"is_disabled": True})

    print()
    print("--- Send Message")
    print(message)
    print("--- --- ---")
    print()

    response = requests.post(url, params=params, timeout=15)
    return response.json()


def notice_price_status(data: dict[str, Any] | None, tickers: dict[str, str] | None = None) -> None:
    if not data:
        return

    sigma_threshold = get_settings().analytics.sigma_threshold
    try:
        status = str(data.get("status", ""))
        sigma_max, sigma_min = sigma_threshold, -sigma_threshold
        sigma = float(data.get("sigma", 0))
        if (not status or "지속" in status) and (sigma_min < sigma < sigma_max):
            return

        ticker = str(data.get("ticker", "Unknown"))
        ma200 = float(data.get("ma200", 0))

        message = f"[{ticker}] {status}"
        if tickers and f"A{ticker}" in tickers:
            message += f"\n{tickers[f'A{ticker}']}"

        if (sigma > sigma_max) or (sigma < sigma_min):
            message += f"\nSIGMA: {sigma:.1f}"
        else:
            message += f"\nSMA200: {ma200:.2f}"

        send_telegram_message(message)
    except Exception as e:  # noqa: BLE001 - report unexpected alert formatting errors via Telegram
        send_telegram_message(
            f"Error in notice_price_status for {data.get('ticker', 'Unknown')}: {e}"
        )


def notice_price_status_batch(
    status_results: list[dict[str, Any]],
    tickers: dict[str, str] | None = None,
) -> None:
    settings = get_settings()
    sigma_threshold = settings.analytics.sigma_threshold
    sep_width = settings.collection.msg_separator_width
    sigma_max, sigma_min = sigma_threshold, -sigma_threshold

    up_breakouts: list[dict[str, Any]] = []
    down_breakouts: list[dict[str, Any]] = []
    sigma_highs: list[dict[str, Any]] = []
    sigma_lows: list[dict[str, Any]] = []

    for data in status_results:
        if not data:
            continue
        status = str(data.get("status", ""))
        sigma = float(data.get("sigma", 0))
        ma200 = float(data.get("ma200", 0))
        if math.isnan(ma200) or math.isnan(sigma):
            continue

        is_up_breakout = "상향 돌파" in status
        is_down_breakout = "하향 돌파" in status
        is_sigma_high = sigma >= sigma_max
        is_sigma_low = sigma <= sigma_min

        if not (is_up_breakout or is_down_breakout or is_sigma_high or is_sigma_low):
            continue

        if is_up_breakout:
            up_breakouts.append(data)
        elif is_down_breakout:
            down_breakouts.append(data)
        elif is_sigma_high:
            sigma_highs.append(data)
        elif is_sigma_low:
            sigma_lows.append(data)

    if not (up_breakouts or down_breakouts or sigma_highs or sigma_lows):
        return

    def _format_line(entry: dict[str, Any]) -> str:
        ticker = str(entry.get("ticker", "Unknown"))
        sigma = float(entry.get("sigma", 0))
        ma200 = float(entry.get("ma200", 0))
        if tickers and f"A{ticker}" in tickers:
            name = tickers[f"A{ticker}"]
            return f"{ticker}  {name}  SMA {ma200:,.0f}  σ {sigma:.1f}"
        return f"[{ticker}]  SMA {ma200:.2f}  σ {sigma:.1f}"

    sep = "─" * sep_width
    parts = ["📊 가격 상태 알림"]
    if up_breakouts:
        parts.append(sep)
        parts.append("▸ 상향 돌파")
        parts.extend(_format_line(d) for d in up_breakouts)
    if down_breakouts:
        parts.append(sep)
        parts.append("▸ 하향 돌파")
        parts.extend(_format_line(d) for d in down_breakouts)
    if sigma_highs:
        parts.append(sep)
        parts.append(f"▸ Sigma 고  ( σ ≥ {sigma_max} )")
        parts.extend(
            _format_line(d)
            for d in sorted(sigma_highs, key=lambda d: d.get("sigma", 0), reverse=True)
        )
    if sigma_lows:
        parts.append(sep)
        parts.append(f"▸ Sigma 저  ( σ ≤ {sigma_min} )")
        parts.extend(_format_line(d) for d in sorted(sigma_lows, key=lambda d: d.get("sigma", 0)))

    send_telegram_message("\n".join(parts))


def send_telegram_dashboard_summary(data: dict[str, Any]) -> None:
    base_url = get_settings().site.base_url
    regime = data["market_regime"]
    sign = "+" if regime["tip_momentum"] > 0 else ""
    market_regime_lines = [
        "🌤️ <b>Market Regime</b>",
        f' •<a href="{base_url}/US/market-regime.html">TIP Mom</a>: {sign}{regime["tip_momentum"]:.1f}%',
    ]

    def get_ticker_link(ticker: str, region: str) -> str:
        if region == "KR":
            return f'<a href="https://stock.naver.com/domestic/stock/{ticker}">{ticker}</a>'
        return f'<a href="https://finance.yahoo.com/quote/{ticker}">{ticker}</a>'

    def format_region_lines(us_parts: list[str], kr_parts: list[str]) -> str:
        lines: list[str] = []
        if us_parts:
            suffix = f" (외 {len(us_parts) - 5}개)" if len(us_parts) > 5 else ""
            lines.append(" 🇺🇸 " + ", ".join(us_parts[:5]) + suffix)
        else:
            lines.append(" 🇺🇸 None")

        if kr_parts:
            suffix = f" (외 {len(kr_parts) - 5}개)" if len(kr_parts) > 5 else ""
            lines.append(" 🇰🇷 " + ", ".join(kr_parts[:5]) + suffix)
        else:
            lines.append(" 🇰🇷 None")
        return "\n".join(lines)

    def format_tickers(entries: list[dict[str, Any]]) -> str:
        us_ticks = [get_ticker_link(e["ticker"], "US") for e in entries if e["region"] == "US"]
        kr_ticks = [get_ticker_link(e["ticker"], "KR") for e in entries if e["region"] == "KR"]
        return format_region_lines(us_ticks, kr_ticks)

    def format_extremes(entries: list[dict[str, Any]]) -> str:
        us_parts = [
            f"{get_ticker_link(e['ticker'], 'US')}({e['t_sigma']})"
            for e in entries
            if e["region"] == "US"
        ]
        kr_parts = [
            f"{get_ticker_link(e['ticker'], 'KR')}({e['t_sigma']})"
            for e in entries
            if e["region"] == "KR"
        ]
        return format_region_lines(us_parts, kr_parts)

    up_ticks = data["trend_breakouts"]["up_breakouts"]
    down_ticks = data["trend_breakouts"]["down_breakouts"]
    overheated = [e for e in data["valuation_extremes"] if e["t_sigma"] > 2.5]
    depressed = [e for e in data["valuation_extremes"] if e["t_sigma"] < -2.5]

    base_dates = data.get("base_dates", {})
    us_date = base_dates.get("US", "N/A")
    kr_date = base_dates.get("KR", "N/A")
    dashboard_lines = [
        f' 🇺🇸 {us_date} | <a href="{base_url}/US/dashboard.html">Dashboard</a>',
        f' 🇰🇷 {kr_date} | <a href="{base_url}/KR/dashboard.html">Dashboard</a>',
    ]

    dq_status = data.get("data_quality_status", [])
    us_dq = [e for e in dq_status if e.get("region") == "US"]
    kr_dq = [e for e in dq_status if e.get("region") == "KR"]
    dq_lines: list[str] = []
    if us_dq or kr_dq:
        us_nan_sum = sum(e.get("count", 0) for e in us_dq)
        kr_nan_sum = sum(e.get("count", 0) for e in kr_dq)
        dq_lines = [
            "──────────────────",
            "⚠️ <b>NaN data</b>",
            f" 🇺🇸 {len(us_dq)} 종목 ({us_nan_sum}일)",
            f" 🇰🇷 {len(kr_dq)} 종목 ({kr_nan_sum}일)",
        ]

    parts = [
        "<b>📊 [Quant Data] Dashboard Summary</b>",
        "",
        *dashboard_lines,
        "",
        *market_regime_lines,
        "──────────────────",
        "📈 <b>EMA200 상향 돌파</b>",
        format_tickers(up_ticks),
        "",
        "📉 <b>EMA200 하향 돌파</b>",
        format_tickers(down_ticks),
        "",
        "🔥 <b>과열 (T-Sigma &gt; 2.5)</b>",
        format_extremes(overheated),
        "",
        "❄️ <b>침체 (T-Sigma &lt; -2.5)</b>",
        format_extremes(depressed),
        *dq_lines,
    ]
    send_telegram_message("\n".join(parts), parse_mode="HTML")
