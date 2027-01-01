import numpy as np
import pandas as pd

from quant_data.storage.tables import check_nans, check_nans_for_cli, resample_monthly


def test_resample_monthly_eom():
    idx = pd.date_range(start="2026-01-01", end="2026-03-15", freq="D")
    df = pd.DataFrame({"Price": range(len(idx))}, index=idx)

    res = resample_monthly(df, method="eom")
    assert len(res) >= 2
    assert any("2026-01-31" in str(d) for d in res.index)
    assert any("2026-02-28" in str(d) for d in res.index)


def test_resample_monthly_current():
    idx = pd.date_range(start="2026-01-01", end="2026-03-15", freq="D")
    df = pd.DataFrame({"Price": range(len(idx))}, index=idx)

    res = resample_monthly(df, method="current", target_day=15)
    assert len(res) == 3
    assert any("2026-01-15" in str(d) for d in res.index)
    assert any("2026-02-15" in str(d) for d in res.index)
    assert any("2026-03-15" in str(d) for d in res.index)


def test_check_nans_for_cli_returns_warnings():
    df = pd.DataFrame({"col1": [1.0, np.nan, 3.0], "col2": [2.0, 4.0, np.nan]})
    df.index = pd.to_datetime(["2026-06-01", "2026-06-02", "2026-06-03"])

    df_out, warnings = check_nans_for_cli(df, fill_nan=False)
    assert len(warnings) > 0
    assert "col1" in warnings[0]
    assert df_out.isna().sum().sum() == 2


def test_check_nans():
    df = pd.DataFrame({"col1": [1.0, np.nan, 3.0], "col2": [2.0, 4.0, np.nan]})
    df.index = pd.to_datetime(["2026-06-01", "2026-06-02", "2026-06-03"])

    nan_info = check_nans(df)
    assert len(nan_info) == 2
    assert nan_info[0]["column"] == "col1"
    assert nan_info[0]["count"] == 1
    assert nan_info[0]["start"] == "2026-06-02"
    assert nan_info[0]["end"] == "2026-06-02"
