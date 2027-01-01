from __future__ import annotations

import io
import time
from collections.abc import Callable
from typing import Any

import FinanceDataReader as fdr
import pandas as pd
import requests

from quant_data.providers.http import DEFAULT_HEADERS, DEFAULT_TIMEOUT_SECONDS

URL_KRX_KIND = "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13"


def fetch_price_history(
    ticker: str,
    start: Any = None,
    end: Any = None,
    max_retries: int = 3,
    delay: float = 1.0,
) -> pd.DataFrame:
    args: list[Any] = [ticker]
    if start is not None:
        args.append(start)
    if end is not None:
        args.append(end)

    for attempt in range(1, max_retries + 1):
        try:
            data = fdr.DataReader(*args)
            if data.empty:
                raise ValueError(f"No data found for {ticker}")
            return data
        except Exception as e:  # noqa: BLE001 - retry transient provider/network failures
            print(f"[{ticker}] Attempt {attempt}/{max_retries} failed: {e}")
            if attempt < max_retries:
                time.sleep(delay)

    err_msg = f"다운로드 실패: {ticker} ({max_retries}회 시도)"
    print(f"⚠️ {err_msg}")
    raise RuntimeError(err_msg)


def fetch_kind_listings(
    session: requests.Session,
    seen_codes: set[str],
    format_code: Callable[[Any], str],
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    try:
        response = session.get(
            URL_KRX_KIND, headers=DEFAULT_HEADERS, timeout=DEFAULT_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        data_frames = pd.read_html(io.BytesIO(response.content), header=0)  # type: ignore[arg-type]
        if not data_frames:
            return items
        df_kind = data_frames[0]
    except Exception as e:  # noqa: BLE001 - partial listing collection continues on secondary source failure
        print(f"⚠️ URL 2 Error (KRX KIND): {e}")
        return items

    added_count = 0
    for _, row in df_kind.iterrows():
        code = format_code(row["종목코드"])
        name = str(row["회사명"]).strip()
        market_category = str(row["시장구분"]).strip()
        if code and code not in seen_codes:
            seen_codes.add(code)
            items.append({"cd": code, "nm": name, "gb": market_category})
            added_count += 1

    print(f"✓ URL 2 (KRX KIND): Total {len(df_kind)}, added {added_count} new items")
    return items
