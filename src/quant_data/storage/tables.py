from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from quant_data.storage.dates import to_timestamp


def select_column_by_name(df: pd.DataFrame, col_name: str) -> pd.Series:
    if col_name in df.columns:
        col = df[col_name]
        if isinstance(col, pd.DataFrame):
            return col.iloc[:, 0]
        return col
    return pd.Series(dtype="float64")


def _format_index_label(value: Any) -> str:
    if hasattr(value, "strftime"):
        return str(value.strftime("%Y-%m-%d"))
    if hasattr(value, "date"):
        return str(value.date())
    return str(value)


def check_nans(df: pd.DataFrame) -> list[dict[str, Any]]:
    nan_info: list[dict[str, Any]] = []
    n_nan = int(df.isna().sum().sum())
    if n_nan > 0:
        for col in df.columns:
            nan_series = df[col].isna()
            nan_count = int(nan_series.sum())
            if nan_count > 0:
                nan_indices = df.index[nan_series.to_numpy(dtype=bool)]
                nan_info.append(
                    {
                        "column": col,
                        "count": nan_count,
                        "start": _format_index_label(nan_indices[0]),
                        "end": _format_index_label(nan_indices[-1]),
                    }
                )
    return nan_info


def check_nans_for_cli(df: pd.DataFrame, fill_nan: bool = False) -> tuple[pd.DataFrame, list[str]]:
    nan_info = check_nans(df)
    warnings: list[str] = []
    if nan_info:
        total_nans = sum(item["count"] for item in nan_info)
        info_lines = [f"{item['column']}: {item['start']} ~ {item['end']}" for item in nan_info]
        warnings.append(f"NaN 값 감지 ({total_nans:,}개)\n" + "\n".join(info_lines))

        if fill_nan:
            df_filled = df.ffill().bfill()
            remaining_nan = int(df_filled.isna().sum().sum())
            if remaining_nan > 0:
                warnings.append(f"Warning: {remaining_nan} NaN values still remain after filling")
            return df_filled, warnings

    return df, warnings


def post_process_price(df: pd.DataFrame) -> pd.DataFrame:
    df_new = df.dropna(how="all").copy()
    if isinstance(df_new.index, pd.DatetimeIndex):
        df_new.index = pd.Index([ts.date() for ts in df_new.index])
    return df_new


def resample_monthly(
    daily_prices: pd.DataFrame, method: str = "eom", target_day: int | None = None
) -> pd.DataFrame:
    if not isinstance(daily_prices.index, pd.DatetimeIndex):
        raise TypeError("daily_prices의 인덱스는 DatetimeIndex 형식이어야 합니다.")
    if daily_prices.empty:
        raise ValueError("daily_prices가 비어 있습니다.")

    daily_prices = daily_prices.sort_index()
    dt_index = pd.DatetimeIndex(daily_prices.index)

    if method == "eom":
        monthly = daily_prices.resample("ME").last()
        last_date = to_timestamp(dt_index[-1])
        prev_months = monthly[
            monthly.index < pd.Timestamp(int(last_date.year), int(last_date.month), 1)
        ]
        current_row = daily_prices.iloc[[-1]].copy()
        combined = pd.concat([prev_months, current_row])
        return combined.loc[~combined.index.duplicated(keep="last")].copy()

    if method == "current":
        if target_day is None:
            target_day = int(to_timestamp(dt_index[-1]).day)

        month_starts = pd.DatetimeIndex(daily_prices.resample("MS").first().index)
        month_start_ts = [to_timestamp(val) for val in month_starts]
        valid_days = np.minimum(target_day, [ts.days_in_month for ts in month_start_ts])
        target_dates = pd.to_datetime(
            {
                "year": [ts.year for ts in month_start_ts],
                "month": [ts.month for ts in month_start_ts],
                "day": valid_days,
            }
        )

        pos = dt_index.searchsorted(target_dates, side="right") - 1
        pos = pos[pos >= 0]

        actual_dates = dt_index[pos]
        monthly_prices = daily_prices.iloc[pos].copy()
        monthly_prices.index = actual_dates
        return monthly_prices

    raise ValueError(f"method는 'eom' 또는 'current'이어야 합니다. (받은 값: {method})")
