from __future__ import annotations

import pandas as pd

from quant_data.config import SheetSpec


def build_sheet_csv_url(spec: SheetSpec) -> str:
    return (
        f"https://docs.google.com/spreadsheets/d/{spec.sheet_id}"
        f"/gviz/tq?tqx=out:csv&sheet={spec.sheet_name}"
    )


def fetch_sheet_table(spec: SheetSpec) -> pd.DataFrame:
    return pd.read_csv(build_sheet_csv_url(spec))


def fetch_sheet_tickers(spec: SheetSpec) -> list[str]:
    url = build_sheet_csv_url(spec)
    try:
        tickers_req_df = pd.read_csv(url)
        if tickers_req_df.empty:
            raise ValueError("Google Spreadsheet 데이터 없음")

        tickers = sorted(set(tickers_req_df["TICKER"].astype(str)))
        print(f"Successfully loaded {len(tickers)} tickers")
        return tickers
    except Exception as e:
        raise RuntimeError(f"티커 목록 로드 실패: {e}") from e
