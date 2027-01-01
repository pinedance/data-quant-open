import numpy as np
import pandas as pd
import pytest

from quant_data.analytics.dashboard import (
    DashboardAnalyzer,
    calculate_average_momentum,
    calculate_ema_crossovers,
    calculate_macd_z,
    calculate_t_sigma,
)
from quant_data.config import ResolvedPaths
from quant_data.publishing.site_builder import (
    build_market_regime_data,
    check_nans_for_dashboard,
    compute_region_derived_tables,
    filter_dashboard_data,
    load_and_clean_dataset,
)


def make_trending_up_series(n=250, daily_return=0.001):
    """Simulate a steadily rising asset (like XLK in a bull run)."""
    prices = [100.0]
    for _ in range(n - 1):
        prices.append(prices[-1] * (1 + daily_return))
    return pd.Series(prices)


def make_mock_daily_prices(length=250, volatility=0.01):
    prices = [100.0]
    rng = np.random.default_rng(42)
    daily_returns = rng.normal(0, volatility, length)
    for i in range(1, length):
        prices.append(prices[-1] * (1 + daily_returns[i]))
    return pd.Series(prices)


def _make_resolved_paths(source_dir, output_dir=None):
    out = output_dir if output_dir is not None else source_dir / "_public"
    return ResolvedPaths(
        templates=source_dir / "templates",
        source=source_dir,
        output=out,
        v2_subdir="v2",
        legacy_subdir="dist",
    )


def test_t_sigma_trending_up_is_positive():
    series = make_trending_up_series(n=250, daily_return=0.001)
    real_z, raw_z, _df_fit, _loc_fit, _scale_fit = calculate_t_sigma(series)
    assert real_z > 0, f"Expected positive t_sigma for trending-up asset, got {real_z}"
    assert raw_z > 0, f"Expected positive raw_z for trending-up asset, got {raw_z}"


def test_t_sigma_trending_down_is_negative():
    series = make_trending_up_series(n=250, daily_return=-0.001)
    real_z, _raw_z, _df_fit, _loc_fit, _scale_fit = calculate_t_sigma(series)
    assert real_z < 0, f"Expected negative t_sigma for falling asset, got {real_z}"


def test_t_sigma_short_series_returns_zeros():
    series = pd.Series([100.0] * 10)
    result = calculate_t_sigma(series)
    assert result == (0.0, 0.0, 0.0, 0.0, 0.0)


def test_t_sigma_returns_five_floats():
    series = make_trending_up_series(n=250)
    result = calculate_t_sigma(series)
    assert len(result) == 5
    assert all(isinstance(v, float) for v in result)


def test_average_momentum_calculation():
    prices = [100.0] * 13
    prices[-1] = 110.0
    prices[-2] = 105.0
    prices[-4] = 100.0
    prices[-7] = 95.0
    prices[-13] = 90.0

    ret_1m = 110.0 / 105.0 - 1
    ret_3m = 110.0 / 100.0 - 1
    ret_6m = 110.0 / 95.0 - 1
    ret_12m = 110.0 / 90.0 - 1
    expected_avg = (ret_1m + ret_3m + ret_6m + ret_12m) / 4

    idx = pd.date_range(end="2026-06-05", periods=13, freq="ME")
    idx_list = list(idx)
    idx_list[-1] = pd.Timestamp("2026-06-05")

    df_prices = pd.Series(prices, index=idx_list)
    avg_mom = calculate_average_momentum(df_prices)
    assert np.isclose(avg_mom, expected_avg)


def test_ema_crossovers():
    prices = [100.0] * 300
    prices[-1] = 200.0

    price_series = pd.Series(prices)
    status, _ema5, _ema200 = calculate_ema_crossovers(price_series)
    assert status == "상향 돌파"


def test_macd_z_above_mean_is_positive():
    series = pd.Series([1.0] * 12 + [3.0])
    daily_prices = make_mock_daily_prices(250)
    z = calculate_macd_z(series, daily_prices)
    assert isinstance(z, float)
    assert z > 0, f"Expected positive macd_z, got {z}"


def test_macd_z_below_mean_is_negative():
    series = pd.Series([2.0] * 12 + [-1.0])
    daily_prices = make_mock_daily_prices(250)
    z = calculate_macd_z(series, daily_prices)
    assert isinstance(z, float)
    assert z < 0, f"Expected negative macd_z, got {z}"


def test_macd_z_raises_value_error_on_missing_daily_prices():
    series = pd.Series([1.0] * 13)
    with pytest.raises(ValueError, match="daily_prices is completely missing"):
        calculate_macd_z(series, None)


def test_macd_z_raises_value_error_on_short_daily_prices():
    series = pd.Series([1.0] * 13)
    daily_prices = make_mock_daily_prices(100)
    with pytest.raises(ValueError, match="must contain at least 200 data points"):
        calculate_macd_z(series, daily_prices)


def test_macd_z_raises_value_error_on_empty_hist_series():
    series = pd.Series([], dtype=float)
    daily_prices = make_mock_daily_prices(250)
    with pytest.raises(ValueError, match="hist_series must not be empty"):
        calculate_macd_z(series, daily_prices)


def test_macd_z_is_float():
    series = pd.Series([float(i) for i in range(14)])
    daily_prices = make_mock_daily_prices(250)
    assert isinstance(calculate_macd_z(series, daily_prices), float)


def test_check_nans_for_dashboard():
    dates = pd.date_range("2026-06-01", periods=5)
    df = pd.DataFrame(
        {
            "AAPL": [100.0, np.nan, np.nan, 103.0, 104.0],
            "MSFT": [200.0, 201.0, 202.0, 203.0, 204.0],
        },
        index=dates,
    )

    names_dict = {"AAPL": "Apple Inc.", "MSFT": "Microsoft Corp."}
    nan_info = check_nans_for_dashboard(df, "US", names_dict)
    assert len(nan_info) == 1
    assert nan_info[0]["column"] == "AAPL"
    assert nan_info[0]["ticker"] == "AAPL"
    assert nan_info[0]["name"] == "Apple Inc."
    assert nan_info[0]["region"] == "US"
    assert nan_info[0]["count"] == 2
    assert nan_info[0]["range"] == "2026-06-02 ~ 2026-06-03"


def test_dashboard_analyzer_rsi():
    df_d = pd.DataFrame({"A": [100.0 + i * 0.05 for i in range(250)]})
    df_d.index = pd.date_range(end="2026-06-10", periods=250, freq="D")

    df_m = pd.DataFrame({"A": [100.0 + i * 1.5 for i in range(20)]})
    df_m.index = pd.date_range(end="2026-05-31", periods=20, freq="ME")

    df_hist = pd.DataFrame({"A": [1.0] * 20})
    df_hist.index = df_m.index

    analyzer = DashboardAnalyzer(
        names_dict={"A": "Asset A"},
        df_us_d=df_d,
        df_us_m=df_m,
        df_us_hist=df_hist,
        df_kr_d=df_d,
        df_kr_m=df_m,
        df_kr_hist=df_hist,
    )
    result = analyzer.analyze()
    assert "rsi_extremes" in result
    assert len(result["rsi_extremes"]) > 0
    item = result["rsi_extremes"][0]
    assert "rsi" in item
    assert "rsi_signal" in item
    assert "rsi_diff" in item
    assert item["ticker"] == "A"

    assert "base_dates" in result
    assert result["base_dates"]["US"] == "2026-06-10"
    assert result["base_dates"]["KR"] == "2026-06-10"


def test_dashboard_analyzer_base_dates():
    df_us = pd.DataFrame({"SPY": [100.0 + i for i in range(250)]})
    df_us.index = pd.date_range(end="2026-09-23", periods=250, freq="D")

    df_kr = pd.DataFrame({"A069500": [100.0 + i for i in range(250)]})
    df_kr.index = pd.date_range(end="2026-09-24", periods=250, freq="D")

    df_m = pd.DataFrame({"SPY": [100.0] * 20, "A069500": [100.0] * 20})
    df_m.index = pd.date_range(end="2026-08-31", periods=20, freq="ME")

    analyzer = DashboardAnalyzer(
        names_dict={},
        df_us_d=df_us,
        df_us_m=df_m.loc[:, ["SPY"]],
        df_us_hist=df_m.loc[:, ["SPY"]],
        df_kr_d=df_kr,
        df_kr_m=df_m.loc[:, ["A069500"]],
        df_kr_hist=df_m.loc[:, ["A069500"]],
    )
    result = analyzer.analyze()
    assert result["base_dates"]["US"] == "2026-09-23"
    assert result["base_dates"]["KR"] == "2026-09-24"

    us_filtered = filter_dashboard_data(result, "US")
    assert us_filtered is not None
    assert us_filtered["base_date"] == "2026-09-23"

    kr_filtered = filter_dashboard_data(result, "KR")
    assert kr_filtered is not None
    assert kr_filtered["base_date"] == "2026-09-24"


def test_load_and_clean_dataset_preserves_tickers_with_nans(tmp_path):
    paths = _make_resolved_paths(tmp_path)
    (tmp_path / "equities/us/price/daily").mkdir(parents=True)
    (tmp_path / "equities/kr/price/daily").mkdir(parents=True)

    dates = pd.date_range("2025-01-01", periods=250, freq="D")
    df_us_d = pd.DataFrame(
        {
            "SPY": [100.0 + i for i in range(250)],
            "QQQ": [200.0 + i for i in range(248)] + [np.nan, np.nan],
            "SHORT_HISTORY": [np.nan] * 100 + [50.0] * 150,
        },
        index=dates,
    )

    df_kr_d = pd.DataFrame({"A069500": [1000.0 + i for i in range(250)]}, index=dates)

    df_us_d.to_csv(tmp_path / "equities/us/price/daily/close.tsv", sep="\t")
    df_kr_d.to_csv(tmp_path / "equities/kr/price/daily/close.tsv", sep="\t")

    (
        df_us_d_clean,
        _df_us_m_clean,
        _df_us_hist_clean,
        _df_kr_d_clean,
        _df_kr_m_clean,
        _df_kr_hist_clean,
        df_us_d_raw,
        _df_kr_d_raw,
    ) = load_and_clean_dataset(paths)

    assert "QQQ" in df_us_d_clean.columns
    assert "SPY" in df_us_d_clean.columns
    assert "SHORT_HISTORY" not in df_us_d_clean.columns
    assert df_us_d_clean["QQQ"].isna().sum() == 0
    assert df_us_d_clean["QQQ"].iloc[-1] == 200.0 + 247
    assert df_us_d_raw["QQQ"].isna().sum() == 2


def test_build_market_regime_data(tmp_path):
    us_d_dir = tmp_path / "source/equities/us/price/daily"
    us_d_dir.mkdir(parents=True)
    out_dir = tmp_path / "_public"

    dates = pd.date_range("2024-01-01", "2025-06-30", freq="D")
    df_raw = pd.DataFrame({"TIP": np.linspace(100.0, 110.0, len(dates))}, index=dates)
    df_raw.to_csv(us_d_dir / "close.tsv", sep="\t")

    paths = _make_resolved_paths(tmp_path / "source", out_dir)
    payload = build_market_regime_data(paths)

    assert payload["base_date"] == "2025-06-30"
    assert payload["raw"]["status"] == "Bullish"
    assert payload["ema3"]["status"] == "Bullish"
    assert len(payload["raw"]["series"]) > 0
    assert len(payload["ema3"]["series"]) > 0
    assert (out_dir / "v2/dashboards/us/market-regime.json").exists()


def test_compute_region_derived_tables():
    dates = pd.date_range("2024-01-01", "2025-06-30", freq="D")
    df_raw = pd.DataFrame({"TIP": np.linspace(100.0, 110.0, len(dates))}, index=dates)
    tables = compute_region_derived_tables(df_raw, "US")

    assert len(tables) == 25
    assert "equities/us/price/daily/ema3.html" in tables
    assert "equities/us/price/monthly/close-eom.html" in tables
    assert "equities/us/signals/macd/monthly/close-eom-histogram.html" in tables
    assert "equities/us/signals/momentum/13612m/daily/close.html" in tables
    assert "equities/us/signals/momentum/13612m/daily/ema3.html" in tables
