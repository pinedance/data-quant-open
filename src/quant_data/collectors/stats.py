from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant_data.collectors.prices import fetch_price_series
from quant_data.config import get_settings
from quant_data.storage.dates import to_timestamp
from quant_data.storage.io import get_dataset_output_path, save_json


def count_days_per_week(sr: pd.Series, years: int, weeks_per_year: int = 52) -> float:
    last_date = to_timestamp(sr.index[-1])
    first_date = last_date - pd.DateOffset(years=years)
    target_sr = sr.loc[pd.DatetimeIndex(sr.index) > first_date]
    return float(len(target_sr)) / years / weeks_per_year


def collect_trading_days() -> Path:
    collection_cfg = get_settings().collection
    years = collection_cfg.trading_days_history_years
    weeks_per_year = collection_cfg.weeks_per_year

    day_end_ts = pd.Timestamp.today().normalize()
    day_start_ts = day_end_ts - pd.DateOffset(months=(years * 12 + 1))
    day_start = day_start_ts.date()
    day_end = day_end_ts.date()
    print(day_start, day_end)

    us_data = fetch_price_series("SPY", day_start, day_end, provider="yahoo")
    kr_data = fetch_price_series("069500", day_start, day_end, provider="krx")

    payload = [
        {
            "key": "days_per_week_in_US",
            "value": count_days_per_week(us_data, years=years, weeks_per_year=weeks_per_year),
        },
        {
            "key": "days_per_week_in_KR",
            "value": count_days_per_week(kr_data, years=years, weeks_per_year=weeks_per_year),
        },
    ]
    print(payload)

    output_path = get_dataset_output_path(get_settings().datasets.trading_days.path)
    save_json(payload, output_path, indent=None)
    return output_path
