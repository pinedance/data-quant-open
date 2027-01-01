from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import requests

from quant_data.config import get_settings
from quant_data.providers import gsheets, krx, naver, yahoo
from quant_data.storage.io import get_dataset_output_path, save_json

MarketScope = Literal["kr", "us", "all"]


def format_kr_ticker_code(raw_code: Any) -> str:
    """Format KR ticker code with 'A' prefix to prevent number/string ambiguity."""
    code_str = str(raw_code).strip()
    if code_str.startswith("A"):
        return code_str
    try:
        return f"A{int(code_str):06d}"
    except (ValueError, TypeError):
        return f"A{code_str}"


def collect_kr_listings(output_root: Path | None = None) -> Path:
    print("Fetching integrated KR listed stock, ETF & ETN list across 4 sources...")
    stock_items: list[dict[str, str]] = []
    seen_codes: set[str] = set()

    with requests.Session() as session:
        stock_items.extend(naver.fetch_stock_listings(session, seen_codes, format_kr_ticker_code))
        stock_items.extend(krx.fetch_kind_listings(session, seen_codes, format_kr_ticker_code))
        stock_items.extend(
            naver.fetch_etf_or_etn_listings(
                session=session,
                url=naver.URL_NAVER_ETF,
                item_list_key="etfItemList",
                market_category="ETF",
                seen_codes=seen_codes,
                source_label="URL 3 (Naver ETF API)",
                format_code=format_kr_ticker_code,
            )
        )
        stock_items.extend(
            naver.fetch_etf_or_etn_listings(
                session=session,
                url=naver.URL_NAVER_ETN,
                item_list_key="etnItemList",
                market_category="ETN",
                seen_codes=seen_codes,
                source_label="URL 4 (Naver ETN API)",
                format_code=format_kr_ticker_code,
            )
        )

    stock_items.sort(key=lambda item: item["cd"])
    output_path = get_dataset_output_path(
        get_settings().datasets.kr_listings.path, output_root=output_root
    )
    save_json({"Co": stock_items}, output_path, indent=2)
    print(f"✓ Integrated KR stocklist saved to {output_path} (Total: {len(stock_items)})")
    return output_path


def collect_us_listings(output_root: Path | None = None) -> Path:
    spec = get_settings().sources.ticker_sheets.us_prices
    print("Fetching US tickers from sheet...")
    tickers = gsheets.fetch_sheet_tickers(spec)
    print(f"Found {len(tickers)} tickers. Resolving names...")

    stock_list: list[dict[str, str]] = []
    for idx, ticker in enumerate(tickers, 1):
        print(f"[{idx}/{len(tickers)}] Fetching info for {ticker}...")
        name = yahoo.fetch_ticker_name(ticker)
        stock_list.append({"cd": ticker, "nm": name, "gb": "US"})

    output_path = get_dataset_output_path(
        get_settings().datasets.us_listings.path, output_root=output_root
    )
    save_json({"Co": stock_list}, output_path, indent=2)
    print(f"✓ US stocklist saved to {output_path}")
    return output_path


def collect_listings(market: MarketScope = "all") -> list[Path]:
    outputs: list[Path] = []
    if market in ("kr", "all"):
        outputs.append(collect_kr_listings())
    if market in ("us", "all"):
        outputs.append(collect_us_listings())
    return outputs
