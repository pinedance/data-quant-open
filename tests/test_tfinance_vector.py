import numpy as np
import pandas as pd

from quant_data.analytics.dashboard import DashboardAnalyzer
from quant_data.analytics.metrics import (
    MOMENTUM_KEYS,
    calculate_average_momentum,
    calculate_daily_average_momentum,
    calculate_daily_momentums,
    calculate_ema_crossovers,
    calculate_macd_z,
    calculate_rsi,
)
from quant_data.storage.tables import resample_monthly


def test_average_momentum_vector():
    prices = pd.DataFrame({"A": [100.0] * 12 + [110.0], "B": [100.0] * 12 + [90.0]})
    result = calculate_average_momentum(prices)
    assert isinstance(result, pd.Series)
    assert result["A"] > 0
    assert result["B"] < 0


def test_ema_crossovers_vector():
    prices = pd.DataFrame({"A": [100.0] * 199 + [200.0], "B": [100.0] * 200})
    _ema5, _ema200, up_break, _down_break, _up_keep = calculate_ema_crossovers(prices)
    assert bool(up_break["A"]) is True
    assert bool(up_break["B"]) is False


def test_macd_z_vector():
    hist = pd.DataFrame({"A": [1.0], "B": [-1.0]})
    prices = pd.DataFrame({"A": [100.0] * 200, "B": [100.0] * 200})
    prices.iloc[-1] = [101.0, 99.0]
    z = calculate_macd_z(hist, prices)
    assert isinstance(z, pd.Series)
    assert z["A"] > 0
    assert z["B"] < 0


def test_analyzer_constructor():
    df_d = pd.DataFrame({"A": [100.0] * 200})
    df_m = pd.DataFrame({"A": [100.0] * 13})
    df_hist = pd.DataFrame({"A": [1.0]})
    analyzer = DashboardAnalyzer(
        names_dict={"A": "Test Asset"},
        df_us_d=df_d,
        df_us_m=df_m,
        df_us_hist=df_hist,
        df_kr_d=df_d,
        df_kr_m=df_m,
        df_kr_hist=df_hist,
    )
    assert analyzer.names_dict["A"] == "Test Asset"


def test_calculate_rsi():
    prices = pd.Series([100.0 + i for i in range(20)])
    rsi = calculate_rsi(prices, period=14)
    assert isinstance(rsi, pd.Series)
    assert len(rsi) == 20
    assert rsi.iloc[-1] > 80.0


def test_nan_mid_series_propagates():
    idx = pd.date_range("2024-01-01", "2025-06-30", freq="D")
    df = pd.DataFrame({"TIP": np.linspace(100.0, 120.0, len(idx))}, index=idx)

    nan_date = pd.Timestamp("2025-03-15")
    df.loc[nan_date, "TIP"] = np.nan

    res = calculate_daily_average_momentum(df)
    assert isinstance(res, pd.DataFrame)
    assert np.isnan(res.loc[nan_date, "TIP"])
    assert np.isnan(res.loc[pd.Timestamp("2025-04-15"), "TIP"])
    assert np.isnan(res.loc[pd.Timestamp("2025-06-15"), "TIP"])
    assert pd.notna(res.loc[pd.Timestamp("2025-04-16"), "TIP"])


def test_daily_average_momentum_holiday_fallback():
    idx = pd.date_range("2024-01-01", "2025-11-05", freq="D")
    idx = idx.difference(pd.to_datetime(["2025-10-01", "2025-10-02"]))
    prices = pd.Series(100.0, index=idx, name="TIP")
    prices.loc[pd.Timestamp("2025-09-30")] = 80.0
    prices.loc[pd.Timestamp("2025-10-03")] = 120.0
    prices.loc[pd.Timestamp("2025-11-02")] = 100.0

    res = calculate_daily_average_momentum(prices)
    assert np.isclose(res.loc[pd.Timestamp("2025-11-02")], 0.0625)


def test_daily_average_momentum_matches_resample_current():
    idx = pd.date_range("2024-01-01", "2025-09-25", freq="B")
    df = pd.DataFrame({"TIP": np.linspace(100.0, 115.0, len(idx))}, index=idx)

    daily_mom = calculate_daily_average_momentum(df)
    assert isinstance(daily_mom, pd.DataFrame)
    monthly_df = resample_monthly(df, method="current")
    expected_last = float(calculate_average_momentum(monthly_df).iloc[0])

    assert np.isclose(float(daily_mom["TIP"].iloc[-1]), expected_last)


def test_calculate_daily_momentums_dict_and_13612m():
    idx = pd.date_range("2024-01-01", "2025-06-30", freq="D")
    df = pd.DataFrame({"TIP": np.linspace(100.0, 120.0, len(idx))}, index=idx)

    moms = calculate_daily_momentums(df)
    assert tuple(moms.keys()) == MOMENTUM_KEYS
    expected_13612m = (moms["1M"] + moms["3M"] + moms["6M"] + moms["12M"]) / 4.0
    assert np.allclose(moms["13612M"].to_numpy(), expected_13612m.to_numpy(), equal_nan=True)
