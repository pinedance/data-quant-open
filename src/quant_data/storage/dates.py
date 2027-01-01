from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd

MONTH_TO_QUARTER: dict[str, str] = {
    "01": "Q1",
    "02": "Q1",
    "03": "Q1",
    "04": "Q2",
    "05": "Q2",
    "06": "Q2",
    "07": "Q3",
    "08": "Q3",
    "09": "Q3",
    "10": "Q4",
    "11": "Q4",
    "12": "Q4",
}


def yyyymm2quarter(yyyymm: str, q_dict: dict[str, str] = MONTH_TO_QUARTER) -> str:
    if not isinstance(yyyymm, str) or len(yyyymm) != 6:
        raise ValueError(f"yyyymm은 6자리 문자열이어야 합니다. (받은 값: {yyyymm!r})")
    year = yyyymm[:4]
    month = yyyymm[4:]
    if month not in q_dict:
        raise ValueError(f"유효하지 않은 월입니다. (받은 값: {month!r})")
    return f"{year}{q_dict[month]}"


def setup_date_range(months: int) -> tuple[dt.date, dt.date]:
    if not isinstance(months, int) or isinstance(months, bool) or months <= 0:
        raise ValueError(f"months는 양의 정수여야 합니다. (받은 값: {months!r})")
    day_end = pd.Timestamp.today()
    day_start = day_end - pd.DateOffset(months=months)
    return day_start.date(), day_end.date()


def to_timestamp(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(str(value))
    if not isinstance(ts, pd.Timestamp) or pd.isna(ts):
        raise ValueError(f"유효하지 않은 날짜 값입니다. (받은 값: {value!r})")
    return ts
