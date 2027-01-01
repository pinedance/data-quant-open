from __future__ import annotations

import time
from typing import Any

import pandas as pd
import yfinance as yf


def fetch_price_history(
    ticker: str,
    start: Any = None,
    end: Any = None,
    max_retries: int = 3,
    delay: float = 1.0,
) -> pd.DataFrame:
    for attempt in range(1, max_retries + 1):
        try:
            data = yf.Ticker(ticker).history(start=start, end=end, auto_adjust=True)
            if isinstance(data.index, pd.DatetimeIndex) and data.index.tz is not None:
                data.index = data.index.tz_localize(None)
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


def fetch_close_series(
    ticker: str,
    start: Any = None,
    end: Any = None,
    max_retries: int = 3,
    delay: float = 1.0,
) -> pd.Series:
    df = fetch_price_history(ticker, start=start, end=end, max_retries=max_retries, delay=delay)
    col = "Adj Close" if "Adj Close" in df.columns else "Close"
    series = df[col]
    if isinstance(series, pd.DataFrame):
        series = series.iloc[:, 0]
    series = series.copy()
    series.name = ticker
    return series


def fetch_ticker_name(ticker: str) -> str:
    try:
        info = yf.Ticker(ticker).info
        return str(info.get("longName") or info.get("shortName") or ticker)
    except Exception as e:  # noqa: BLE001 - fall back to ticker symbol when metadata lookup fails
        print(f"⚠️ Error fetching {ticker}: {e}")
        return ticker


def fetch_daily_market_series(ticker: str, years: int = 1) -> pd.DataFrame:
    start_date = (pd.Timestamp.today().normalize() - pd.DateOffset(years=years)).strftime(
        "%Y-%m-%d"
    )
    raw_df = fetch_price_history(ticker, start=start_date)
    price_col = "Close" if "Close" in raw_df.columns else "Adj Close"
    close_series = raw_df[price_col]
    if isinstance(close_series, pd.DataFrame):
        close_series = close_series.iloc[:, 0]

    rst_index = pd.to_datetime(raw_df.index).strftime("%Y%m%d")
    rst_df = pd.DataFrame({"closePrice": close_series.round(2).to_numpy()}, index=rst_index)
    rst_df = rst_df.loc[~rst_df.index.duplicated(keep="last")].copy()
    rst_df.index.name = "localDate"
    return rst_df
