from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

import pandas as pd
import requests
from bs4 import BeautifulSoup

from quant_data.providers.http import DEFAULT_HEADERS, DEFAULT_TIMEOUT_SECONDS, get_json

URL_NAVER_STOCK = (
    "https://stock.naver.com/api/domestic/market/stock/default?marketType=ALL&pageSize=4000"
)
URL_NAVER_ETF = "https://finance.naver.com/api/sise/etfItemList.nhn"
URL_NAVER_ETN = "https://finance.naver.com/api/sise/etnItemList.nhn"

NAVER_SOSOK_MARKET_MAP: dict[str, str] = {"0": "유가", "1": "코스닥", "2": "코넥스"}


def fetch_stock_listings(
    session: requests.Session,
    seen_codes: set[str],
    format_code: Callable[[Any], str],
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    try:
        response = session.get(
            URL_NAVER_STOCK, headers=DEFAULT_HEADERS, timeout=DEFAULT_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        raw_items = response.json()
    except (requests.RequestException, ValueError) as e:
        print(f"⚠️ URL 1 Error (Naver Stock API): {e}")
        return items

    added_count = 0
    for raw_item in raw_items:
        code = format_code(raw_item.get("itemcode", ""))
        name = str(raw_item.get("itemname", "")).strip()
        market_category = NAVER_SOSOK_MARKET_MAP.get(str(raw_item.get("sosok")), "KRX")
        if code and code not in seen_codes:
            seen_codes.add(code)
            items.append({"cd": code, "nm": name, "gb": market_category})
            added_count += 1

    print(f"✓ URL 1 (Naver Stock API): Loaded {added_count} stocks")
    return items


def fetch_etf_or_etn_listings(
    session: requests.Session,
    url: str,
    item_list_key: str,
    market_category: str,
    seen_codes: set[str],
    source_label: str,
    format_code: Callable[[Any], str],
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    try:
        response = session.get(url, headers=DEFAULT_HEADERS, timeout=DEFAULT_TIMEOUT_SECONDS)
        response.raise_for_status()
        json_data = response.json()
        raw_items = json_data.get("result", {}).get(item_list_key, [])
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"⚠️ {source_label} Error: {e}")
        return items

    added_count = 0
    for raw_item in raw_items:
        code = format_code(raw_item.get("itemcode", ""))
        name = str(raw_item.get("itemname", "")).strip()
        if code and code not in seen_codes:
            seen_codes.add(code)
            items.append({"cd": code, "nm": name, "gb": market_category})
            added_count += 1

    print(f"✓ {source_label}: Total {len(raw_items)}, added {added_count} new items")
    return items


def fetch_chart_series(url: str, keys: Sequence[str] | None = None) -> pd.DataFrame:
    raw_df = pd.DataFrame.from_dict(get_json(url, keys))
    return raw_df.set_index("localDate").loc[:, ["closePrice"]]


def fetch_fchart_recent_prices(
    ticker: str,
    days: int,
    max_retries: int = 3,
    delay: float = 2.0,
) -> pd.DataFrame:
    url = (
        f"https://fchart.stock.naver.com/sise.nhn"
        f"?symbol={ticker}&timeframe=day&count={days}&requestType=0"
    )
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(url, headers=DEFAULT_HEADERS, timeout=30)
            response.raise_for_status()
            soup = BeautifulSoup(response.content, "xml")
            rows = [str(item["data"]).split("|") for item in soup.select("item")]
            columns = pd.Index(["Date", "Open", "High", "Low", "Close", "Volume"])
            df_inf = pd.DataFrame(rows, columns=columns)
            df_inf.index = pd.to_datetime(df_inf["Date"])
            return df_inf.drop("Date", axis=1).astype(float)
        except Exception as e:  # noqa: BLE001 - retry transient HTTP/XML failures
            print(f"\n⚠️ [{ticker}] {attempt}차 수집 실패: {e}")
            if attempt < max_retries:
                time.sleep(delay)

    raise RuntimeError(f"Naver fchart fetch failed for {ticker} after {max_retries} attempts")
