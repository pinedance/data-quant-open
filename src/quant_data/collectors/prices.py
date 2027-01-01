from __future__ import annotations

import os
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from tqdm import tqdm

from quant_data.config import get_settings
from quant_data.providers import gsheets, http, krx, naver, yahoo
from quant_data.publishing.notifier import send_telegram_message
from quant_data.storage.dates import setup_date_range
from quant_data.storage.io import get_dataset_output_path, save_df_as_tsv
from quant_data.storage.tables import (
    check_nans_for_cli,
    post_process_price,
    select_column_by_name,
)

MarketScope = Literal["kr", "us", "all"]
PriceProvider = Literal["krx", "yahoo", "auto"]


def normalize_kr_price_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return df.rename(
        columns=lambda col: col[1:] if isinstance(col, str) and col.startswith("A") else col
    )


def fetch_price_series(
    ticker: str,
    start_date: Any,
    end_date: Any = None,
    provider: PriceProvider = "auto",
) -> pd.Series:
    min_data_points = get_settings().collection.min_data_points
    m_kr = re.match(r"[0-9a-zA-Z]{6,6}", ticker)
    ticker_type = "KR" if (m_kr is not None and m_kr[0] == ticker) else "US"

    if provider == "krx":
        df = krx.fetch_price_history(ticker, start=start_date, end=end_date)
    elif provider == "yahoo":
        df = yahoo.fetch_price_history(ticker, start=start_date, end=end_date)
    elif provider == "auto":
        if ticker_type == "KR":
            df = yahoo.fetch_price_history(f"{ticker}.KS", start=start_date, end=end_date)
            if len(df) < min_data_points:
                print(f"No primary data for {ticker}, trying KRX")
                df = krx.fetch_price_history(ticker, start=start_date, end=end_date)
        else:
            df = yahoo.fetch_price_history(ticker, start=start_date, end=end_date)
    else:
        raise ValueError(f"Unknown provider: '{provider}'. Expected: 'krx', 'yahoo', 'auto'")

    col = "Adj Close" if "Adj Close" in df.columns else "Close"
    series = df[col]
    if isinstance(series, pd.DataFrame):
        series = series.iloc[:, 0]
    series = series.copy()
    series.name = ticker
    return series


def _fetch_single_price(
    ticker: str,
    start_date: Any,
    old_data: pd.DataFrame,
    provider: PriceProvider,
) -> tuple[str, pd.Series | None, bool]:
    try:
        new_data = fetch_price_series(ticker.strip(), start_date, provider=provider)
        if not new_data.empty and not new_data.isna().all():
            return ticker, new_data, False
    except Exception as e:  # noqa: BLE001 - fall back to cached price series per ticker
        print(f"Error fetching {ticker}: {e}")

    ticker_data = select_column_by_name(old_data, ticker)
    if not ticker_data.empty:
        print(f"[{ticker}] Using existing data (fallback)")
        return ticker, ticker_data, True

    return ticker, None, True


def fetch_prices_batch(
    tickers: Sequence[str],
    start_date: Any,
    old_data: pd.DataFrame,
    provider: PriceProvider = "yahoo",
    max_workers: int | None = None,
) -> tuple[pd.DataFrame, str | None]:
    if not tickers:
        raise ValueError("tickers is empty")

    collection_cfg = get_settings().collection
    total = len(tickers)
    workers = (
        max_workers
        if max_workers is not None
        else min((os.cpu_count() or 1) * 2, collection_cfg.max_worker_threads)
    )
    print(f"Fetching {total} tickers (parallel, workers={workers})")

    ticker_to_data: dict[str, pd.Series] = {}
    success_cnt = 0
    fallback_cnt = 0
    failed_cnt = 0

    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_ticker = {
            executor.submit(_fetch_single_price, ticker, start_date, old_data, provider): ticker
            for ticker in tickers
        }
        for i, future in enumerate(as_completed(future_to_ticker), 1):
            ticker, data, used_fallback = future.result()
            print(f"[{i}/{total}] {ticker}: {'fallback' if used_fallback else 'ok'}")
            if data is not None:
                ticker_to_data[ticker] = data
                if used_fallback:
                    fallback_cnt += 1
                else:
                    success_cnt += 1
            else:
                failed_cnt += 1

    if success_cnt + fallback_cnt == 0:
        raise RuntimeError("가격 데이터를 단 1개도 다운로드하지 못했습니다")

    warning_msg: str | None = None
    if success_cnt / total < collection_cfg.success_rate_warning_threshold:
        warning_msg = f"성공 {success_cnt}/{total} (fallback {fallback_cnt}, 실패 {failed_cnt})"
        print(f"신규 다운로드 성공률 낮음: {warning_msg}")
    else:
        print(
            f"Download complete — 성공 {success_cnt}, fallback {fallback_cnt}, "
            f"실패 {failed_cnt} (total {total})"
        )

    available = [t for t in tickers if t in ticker_to_data]
    return pd.DataFrame({t: ticker_to_data[t] for t in available}), warning_msg


def collect_kr_prices() -> Path:
    settings = get_settings()
    day_start, _day_end = setup_date_range(settings.collection.price_history_months)
    print(f"Start date: {day_start}")

    raw_tickers = gsheets.fetch_sheet_tickers(settings.sources.ticker_sheets.kr_prices)
    etf_tickers: list[str] = []
    for raw_tk in raw_tickers:
        try:
            etf_tickers.append(f"{int(raw_tk):06d}")
        except ValueError:
            print(raw_tk)
            etf_tickers.append(raw_tk)
    etf_tickers = sorted(etf_tickers)

    output_path = get_dataset_output_path(settings.datasets.kr_daily_prices.path)
    try:
        prev_price = normalize_kr_price_columns(
            http.load_html_table(settings.site.fallback_urls.kr_daily_prices)
        )
        price_raw_df, download_warning = fetch_prices_batch(
            etf_tickers, day_start, prev_price, provider="krx"
        )
        if download_warning:
            send_telegram_message(f"⚠️ [KRX] 다운로드 실패: {download_warning}")

        if price_raw_df.empty:
            send_telegram_message("🚨 ETF 데이터 수집 실패\n수집된 데이터 없음")
            raise ValueError("No ETF data could be collected")

        if len(price_raw_df.columns) != len(etf_tickers):
            missing_count = len(etf_tickers) - len(price_raw_df.columns)
            send_telegram_message(f"⚠️ [KRX] {missing_count}개 티커 수집 실패")

        prefixed_df = price_raw_df.rename(columns=lambda c: f"A{c}")
        price_raw, nan_warnings = check_nans_for_cli(prefixed_df)
        if nan_warnings:
            send_telegram_message("⚠️ [KRX] 데이터 결측치(NaN) 감지 (대시보드 참조)")
        price_raw = post_process_price(price_raw.astype("float64"))
        save_df_as_tsv(price_raw, output_path)
        send_telegram_message("✅ [KRX] 가격 업데이트 완료")
        return output_path
    except Exception as e:
        send_telegram_message(f"❌ [KRX] 가격 업데이트 실패: {e}")
        raise


def collect_kr_recent_prices() -> Path:
    settings = get_settings()
    days = settings.collection.price_history_months
    day_end = pd.Timestamp.today().normalize()
    day_start = day_end - pd.Timedelta(days=days)
    print("Start Date:", day_start.date(), "End Date:", day_end.date())

    tickers_df = gsheets.fetch_sheet_table(settings.sources.ticker_sheets.kr_prices)
    etf_tickers = sorted(f"{int(tk):06d}" for tk in tickers_df["TICKER"].tolist())
    print("Tickers to fetch:", etf_tickers)

    print("Fetching recent KR price data...")
    price_raw_lst = [
        naver.fetch_fchart_recent_prices(ticker.strip(), days)["Close"]
        for ticker in tqdm(etf_tickers)
    ]

    price_raw = pd.concat(price_raw_lst, axis=1)
    if isinstance(price_raw.index, pd.DatetimeIndex):
        price_raw.index = pd.Index([ts.date() for ts in price_raw.index])
    price_raw.columns = [f"A{ticker}" for ticker in etf_tickers]
    price_raw = price_raw.astype("float64")

    output_path = get_dataset_output_path(settings.datasets.kr_daily_recent_prices.path)
    save_df_as_tsv(price_raw, output_path)
    print("Successfully completed recent KR price data update.")
    return output_path


def collect_us_prices() -> Path:
    settings = get_settings()
    day_start, _day_end = setup_date_range(settings.collection.price_history_months)
    print(f"Start date: {day_start}")

    etf_tickers = gsheets.fetch_sheet_tickers(settings.sources.ticker_sheets.us_prices)
    output_path = get_dataset_output_path(settings.datasets.us_daily_prices.path)
    try:
        prev_price = http.load_html_table(settings.site.fallback_urls.us_daily_prices)
        price_raw_df, download_warning = fetch_prices_batch(
            etf_tickers, day_start, prev_price, provider="yahoo"
        )
        if download_warning:
            send_telegram_message(f"⚠️ [YAHOO] 다운로드 실패: {download_warning}")

        if price_raw_df.empty:
            send_telegram_message("🚨 ETF 데이터 수집 실패\n수집된 데이터 없음")
            raise ValueError("No ETF data could be collected")

        if len(price_raw_df.columns) != len(etf_tickers):
            missing_count = len(etf_tickers) - len(price_raw_df.columns)
            send_telegram_message(f"⚠️ [YAHOO] {missing_count}개 티커 수집 실패")

        price_raw, nan_warnings = check_nans_for_cli(price_raw_df)
        if nan_warnings:
            send_telegram_message("⚠️ [YAHOO] 데이터 결측치(NaN) 감지 (대시보드 참조)")
        price_raw = post_process_price(price_raw.astype("float64"))
        save_df_as_tsv(price_raw, output_path)
        send_telegram_message("✅ [YAHOO] 가격 업데이트 완료")
        return output_path
    except Exception as e:
        send_telegram_message(f"❌ [YAHOO] 가격 업데이트 실패: {e}")
        raise


def collect_prices(market: MarketScope = "all", include_recent: bool = False) -> list[Path]:
    outputs: list[Path] = []
    if market in ("kr", "all"):
        outputs.append(collect_kr_prices())
        if include_recent:
            outputs.append(collect_kr_recent_prices())
    if market in ("us", "all"):
        outputs.append(collect_us_prices())
    return outputs
