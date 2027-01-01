from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd
import requests

DEFAULT_HEADERS: dict[str, str] = {"User-Agent": "Mozilla/5.0"}
DEFAULT_TIMEOUT_SECONDS = 10

_session = requests.Session()


def get_json(url: str, keys: Sequence[str] | None = None) -> Any:
    keys_to_follow = ("result",) if keys is None else tuple(keys)
    response = _session.get(url, headers=DEFAULT_HEADERS, timeout=DEFAULT_TIMEOUT_SECONDS)
    response.raise_for_status()
    result = response.json()
    for key in keys_to_follow:
        result = result[key]
    return result


def load_html_table(url: str) -> pd.DataFrame:
    try:
        df = pd.read_html(url, index_col=0, header=0)[0]
        dt_index = pd.to_datetime(df.index)
        if dt_index.tz is not None:
            dt_index = dt_index.tz_localize(None)
        df.index = dt_index
        return df
    except Exception as e:  # noqa: BLE001 - fallback to empty DataFrame on unreachable/invalid remote HTML
        print(f"Error loading prev data: {e}")
        return pd.DataFrame()
