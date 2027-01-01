from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Literal

import pandas as pd

from quant_data.collectors.prices import fetch_price_series
from quant_data.config import DailyMarketSpec, get_settings
from quant_data.providers import gsheets, naver, yahoo
from quant_data.providers.ecos import Ecos, EcosApiError
from quant_data.storage.dates import yyyymm2quarter
from quant_data.storage.io import get_dataset_output_path, save_df_as_tsv

IndicatorScope = Literal[
    "daily",
    "monthly",
    "markets",
    "kr-rates",
    "us-fx",
    "kr-macro",
    "kr-exports",
    "all",
]


def _require_ecos_client() -> Ecos:
    service_key = os.getenv("ECOS_KEY")
    if not service_key:
        raise ValueError("!!! There is no Service Key of ECOS API !!!")
    return Ecos(service_key)


def fetch_daily_market_indicator(spec: DailyMarketSpec) -> pd.DataFrame:
    if spec.provider == "yahoo":
        if not spec.ticker:
            raise ValueError(f"Missing ticker for yahoo indicator '{spec.name}'")
        return yahoo.fetch_daily_market_series(spec.ticker)
    if spec.provider == "naver":
        if not spec.url:
            raise ValueError(f"Missing url for naver indicator '{spec.name}'")
        return naver.fetch_chart_series(spec.url, spec.keys)
    raise ValueError(f"Unsupported provider '{spec.provider}' for indicator '{spec.name}'")


def collect_daily_markets() -> Path:
    specs = get_settings().sources.daily_markets
    data_lst: list[pd.DataFrame] = []

    print("Start Downloading Daily Market Indicators")
    for spec in specs:
        df = fetch_daily_market_indicator(spec)
        data_lst.append(df)
        print(" - Downloaded:", spec.name)

    df_d = pd.concat(data_lst, axis=1)
    df_d.columns = [spec.name for spec in specs]
    df_d.index = pd.to_datetime(df_d.index, format="%Y%m%d")
    df_d.index.name = "localDate"
    df_d = df_d.sort_index().astype("float64")

    output_path = get_dataset_output_path(get_settings().datasets.global_daily_markets.path)
    save_df_as_tsv(df_d, output_path)
    print("Successfully completed daily market indicators update.")
    return output_path


def collect_kr_daily_rates() -> Path:
    settings = get_settings()
    api = _require_ecos_client()
    print("ECOS API module is Ready.")

    today = dt.datetime.now(tz=dt.UTC)
    close_d = (today + dt.timedelta(days=settings.collection.kr_rates_forward_days)).strftime(
        "%Y%m%d"
    )
    open_d = (today - dt.timedelta(days=settings.collection.kr_rates_lookback_days)).strftime(
        "%Y%m%d"
    )
    print("Search Range:", {"open_D": open_d, "close_D": close_d})

    select_cols = ["시점", "값"]
    collected: dict[str, pd.DataFrame] = {}

    for spec in settings.sources.kr_daily_rates:
        try:
            df = api.get_statistic_search(
                table_code=spec.table_code,
                cycle="D",
                start_date=open_d,
                end_date=close_d,
                item_code1=spec.item_code1,
                item_code2=spec.item_code2,
            )
        except EcosApiError as e:
            if e.is_auth_error:
                raise
            print(f"!!! 데이터 수집 실패: {spec.name} — {e}")
            continue
        except Exception as e:  # noqa: BLE001 - continue collecting remaining indicators
            print(f"!!! 데이터 수집 실패: {spec.name} — {e}")
            continue
        if df is None:
            print("!!! 데이터가 없습니다.", spec.name)
            continue
        collected[spec.name] = df[select_cols].set_index(select_cols[0])
        print("* Data Downloaded:", spec.name)

    if not collected:
        raise ValueError("!!! There is no Data Downloaded from ECOS API !!!")

    df_d = pd.concat(list(collected.values()), axis=1)
    df_d.columns = list(collected.keys())
    df_d = df_d.astype("float64")

    output_path = get_dataset_output_path(settings.datasets.kr_daily_rates.path)
    save_df_as_tsv(df_d, output_path)
    return output_path


def collect_us_daily_fx() -> Path:
    settings = get_settings()
    days = settings.collection.price_history_months
    day_end = pd.Timestamp.today().normalize()
    day_start = day_end - pd.Timedelta(days=days)
    print(day_start.date(), day_end.date())

    tickers_df = gsheets.fetch_sheet_table(settings.sources.ticker_sheets.us_daily_fx)
    tickers = sorted(set(tickers_df["TICKER"].astype(str)))
    print(tickers)

    series_list = [
        fetch_price_series(ticker.strip(), day_start.date(), provider="yahoo") for ticker in tickers
    ]
    deduped = [pd.Series(sr.loc[~sr.index.duplicated(keep="first")]) for sr in series_list]

    fx_df = pd.concat(deduped, axis=1, join="inner")
    if isinstance(fx_df.index, pd.DatetimeIndex):
        fx_df.index = pd.Index([ts.date() for ts in fx_df.index])
    fx_df.columns = tickers
    fx_df = fx_df.astype("float64")

    output_path = get_dataset_output_path(settings.datasets.us_daily_fx.path)
    save_df_as_tsv(fx_df, output_path)
    return output_path


def _step_back_quarter(year_q: str) -> str:
    year = int(year_q[:4])
    quarter = int(year_q[5])
    if quarter > 1:
        return f"{year}Q{quarter - 1}"
    return f"{year - 1}Q4"


def _yyyymm_to_ordinal(period: object) -> int | None:
    text = str(period).strip()
    if len(text) == 6 and text.isdigit():
        year = int(text[:4])
        month = int(text[4:6])
        if 1 <= month <= 12:
            return year * 12 + month
    return None


def _warn_stale_monthly_series(df: pd.DataFrame, max_lag_months: int = 6) -> list[str]:
    ordinals = [
        (str(idx), ord_val) for idx in df.index if (ord_val := _yyyymm_to_ordinal(idx)) is not None
    ]
    if not ordinals:
        return []

    latest_period, latest_ord = max(ordinals, key=lambda item: item[1])
    stale: list[str] = []
    for col in df.columns:
        last_valid = df[col].last_valid_index()
        if last_valid is None:
            print(f"⚠️  Stale monthly indicator '{col}': no valid values")
            stale.append(str(col))
            continue
        col_ord = _yyyymm_to_ordinal(last_valid)
        if col_ord is None:
            continue
        lag = latest_ord - col_ord
        if lag > max_lag_months:
            print(
                f"⚠️  Stale monthly indicator '{col}': last value at {last_valid} "
                f"({lag} months behind {latest_period})"
            )
            stale.append(str(col))
    return stale


def collect_kr_monthly_macro() -> tuple[Path, Path | None]:
    settings = get_settings()
    api = _require_ecos_client()
    print("ECOS API module is Ready.")

    open_m = settings.collection.kr_macro_start_month
    close_m = (
        dt.datetime.now(tz=dt.UTC) + dt.timedelta(days=settings.collection.kr_macro_forward_days)
    ).strftime("%Y%m")
    open_q = yyyymm2quarter(open_m)
    close_q = yyyymm2quarter(close_m)
    print(
        "Search Range:",
        {"open_M": open_m, "close_M": close_m, "open_Q": open_q, "close_Q": close_q},
    )

    select_cols = ["시점", "값"]
    data_m: dict[str, pd.DataFrame] = {}
    data_q: dict[str, pd.DataFrame] = {}

    for spec in settings.sources.kr_monthly_macro:
        target_bucket = data_q if spec.cycle == "Q" else data_m
        df: pd.DataFrame | None = None

        if spec.cycle == "Q":
            try:
                df = api.get_statistic_search(
                    table_code=spec.table_code,
                    cycle="Q",
                    start_date=open_q,
                    end_date=close_q,
                    item_code1=spec.item_code1,
                    item_code2=spec.item_code2,
                )
            except EcosApiError as e:
                if e.is_auth_error:
                    raise
                df = None
            except Exception:  # noqa: BLE001 - retry prior quarters when latest quarter is unpublished
                df = None

            if df is None:
                probe_q = _step_back_quarter(close_q)
                for _attempt in range(4):
                    try:
                        print(f"Checking BOK quarterly data for {spec.name} at {probe_q}...")
                        df = api.get_statistic_search(
                            table_code=spec.table_code,
                            cycle="Q",
                            start_date=open_q,
                            end_date=probe_q,
                            item_code1=spec.item_code1,
                            item_code2=spec.item_code2,
                        )
                        if df is not None and not df.empty:
                            print(f"✓ Found published quarterly data at {probe_q} for {spec.name}")
                            break
                    except EcosApiError as e:
                        if e.is_auth_error:
                            raise
                        df = None
                    except Exception:  # noqa: BLE001 - step back to previous quarter
                        df = None
                    probe_q = _step_back_quarter(probe_q)
        else:
            try:
                df = api.get_statistic_search(
                    table_code=spec.table_code,
                    cycle="M",
                    start_date=open_m,
                    end_date=close_m,
                    item_code1=spec.item_code1,
                    item_code2=spec.item_code2,
                )
            except EcosApiError as e:
                if e.is_auth_error:
                    raise
                print(f"!!! 데이터 수집 실패: {spec.name} — {e}")
                continue
            except Exception as e:  # noqa: BLE001 - continue collecting remaining indicators
                print(f"!!! 데이터 수집 실패: {spec.name} — {e}")
                continue

        if df is None:
            print("!!! 데이터가 없습니다.", spec.name)
            continue
        target_bucket[spec.name] = df[select_cols].set_index(select_cols[0])
        print("Data Downloaded:", spec.name)

    if not data_m:
        raise RuntimeError("No monthly macro data downloaded from ECOS API.")

    df_m = pd.concat(list(data_m.values()), axis=1)
    df_m.columns = list(data_m.keys())
    df_m = df_m.astype("float64")
    _warn_stale_monthly_series(df_m)
    output_m = get_dataset_output_path(settings.datasets.kr_monthly_macro.path)
    save_df_as_tsv(df_m, output_m)

    if not data_q:
        print("⚠️  No quarterly macro data downloaded from ECOS API; skipping quarterly output.")
        return output_m, None

    df_q = pd.concat(list(data_q.values()), axis=1)
    df_q.columns = list(data_q.keys())
    df_q = df_q.astype("float64")
    output_q = get_dataset_output_path(settings.datasets.kr_quarterly_macro.path)
    save_df_as_tsv(df_q, output_q)

    return output_m, output_q


def collect_kr_monthly_exports() -> Path:
    spec = get_settings().sources.ticker_sheets.kr_monthly_exports
    req_df = gsheets.fetch_sheet_table(spec)
    print(req_df.head())
    output_path = get_dataset_output_path(get_settings().datasets.kr_monthly_exports.path)
    save_df_as_tsv(req_df, output_path)
    return output_path


def collect_indicators(scope: IndicatorScope = "all") -> list[Path]:
    outputs: list[Path] = []
    if scope in ("markets", "daily", "all"):
        outputs.append(collect_daily_markets())
    if scope in ("us-fx", "daily", "all"):
        outputs.append(collect_us_daily_fx())
    if scope in ("kr-rates", "daily", "all"):
        outputs.append(collect_kr_daily_rates())
    if scope in ("kr-macro", "monthly", "all"):
        outputs.extend(path for path in collect_kr_monthly_macro() if path is not None)
    if scope in ("kr-exports", "monthly", "all"):
        outputs.append(collect_kr_monthly_exports())
    return outputs
