from __future__ import annotations

import math
import operator
from functools import reduce
from typing import Any, overload

import numpy as np
import pandas as pd
from scipy import stats

from quant_data.config import get_settings

MOMENTUM_MONTH_OFFSETS = (1, 3, 6, 12)
MOMENTUM_AVG_KEY = "13612M"
MOMENTUM_KEYS = tuple(f"{m}M" for m in MOMENTUM_MONTH_OFFSETS) + (MOMENTUM_AVG_KEY,)


def get_price_status(ticker: str, raw_hist: pd.Series | pd.DataFrame) -> dict[str, Any] | None:
    settings = get_settings()
    ma_short = settings.analytics.ma_short_window
    ma_long = settings.analytics.ma_long_window

    hist = raw_hist.to_frame() if isinstance(raw_hist, pd.Series) else raw_hist.copy()

    if hist.empty or len(hist) < 2:
        return None

    if hist.shape[1] != 1:
        raise ValueError(f"[{ticker}] _hist는 1개 컬럼이어야 합니다. (받은 값: {hist.shape[1]}개)")

    hist.columns = ["Close"]
    hist["MA005"] = hist["Close"].rolling(window=ma_short).mean()
    hist["STD005"] = hist["Close"].rolling(window=ma_short).std()
    hist["MA200"] = hist["Close"].rolling(window=ma_long).mean()
    hist["STD200"] = hist["Close"].rolling(window=ma_long).std()

    recent = hist.iloc[-1]
    ma200 = float(recent["MA200"])
    std200 = float(recent["STD200"])
    current_price = float(recent["MA005"])

    prev_data = hist.iloc[-2]
    prev_ma200 = float(prev_data["MA200"])
    prev_price = float(prev_data["MA005"])

    if math.isnan(ma200) or math.isnan(std200):
        sigma = 0.0
        status = "데이터부족"
    elif std200 > 0:
        sigma = (current_price - ma200) / std200
        if current_price > ma200 and prev_price <= prev_ma200:
            status = "상향 돌파"
        elif current_price > ma200 and prev_price > prev_ma200:
            status = f"상향 지속({sigma:.1f})"
        elif current_price < ma200 and prev_price >= prev_ma200:
            status = "하향 돌파"
        elif current_price < ma200 and prev_price < prev_ma200:
            status = f"하향 지속({sigma:.1f})"
        else:
            status = "중립"
    else:
        sigma = 0.0
        status = "중립"

    rst: dict[str, Any] = {
        "ticker": ticker,
        "current_price": current_price,
        "ma200": ma200,
        "std200": std200,
        "sigma": sigma,
        "status": status,
    }

    ma_str = f"{ma200:.2f}" if not math.isnan(ma200) else "0.00"
    print(f"{rst['ticker']}: {rst['current_price']:.2f} | MA200: {ma_str} | 상태: {rst['status']}")
    return rst


def process_price_status(
    etf_tickers: list[str], etf_data_raw: list[pd.Series | pd.DataFrame]
) -> list[dict[str, Any]]:
    if len(etf_tickers) != len(etf_data_raw):
        raise ValueError(
            f"etf_tickers({len(etf_tickers)})와 etf_data_raw({len(etf_data_raw)}) 길이가 다릅니다."
        )
    status_results: list[dict[str, Any]] = []
    errors: list[str] = []
    for ticker, hist in zip(etf_tickers, etf_data_raw, strict=True):
        try:
            status_data = get_price_status(ticker, hist)
            if status_data:
                status_results.append(status_data)
        except Exception as e:  # noqa: BLE001 - continue evaluating remaining tickers
            errors.append(f"Error processing status for {ticker}: {e}")

    if errors:
        print("\n".join(errors))
    return status_results


@overload
def calculate_macd(
    df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.DataFrame, pd.DataFrame]: ...


@overload
def calculate_macd(
    df: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.Series, pd.Series]: ...


def calculate_macd(
    df: pd.DataFrame | pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.DataFrame | pd.Series, pd.DataFrame | pd.Series]:
    ema_fast = df.ewm(span=fast, adjust=False).mean()
    ema_slow = df.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    macd_histogram = macd_line - signal_line
    return macd_line, macd_histogram


@overload
def calculate_average_momentum(prices_df: pd.Series) -> float: ...


@overload
def calculate_average_momentum(prices_df: pd.DataFrame) -> pd.Series: ...


def calculate_average_momentum(prices_df: pd.DataFrame | pd.Series) -> pd.Series | float:
    if len(prices_df) < 13:
        if isinstance(prices_df, pd.Series):
            return 0.0
        return pd.Series(0.0, index=prices_df.columns)
    p_curr = prices_df.iloc[-1]
    p_1m = prices_df.iloc[-2]
    p_3m = prices_df.iloc[-4]
    p_6m = prices_df.iloc[-7]
    p_12m = prices_df.iloc[-13]

    r1 = (p_curr / p_1m) - 1
    r3 = (p_curr / p_3m) - 1
    r6 = (p_curr / p_6m) - 1
    r12 = (p_curr / p_12m) - 1
    result = (r1 + r3 + r6 + r12) / 4.0
    if isinstance(prices_df, pd.Series):
        return float(result)
    return result  # type: ignore[return-value]


@overload
def calculate_daily_momentum(daily_prices: pd.Series, months: int) -> pd.Series: ...


@overload
def calculate_daily_momentum(daily_prices: pd.DataFrame, months: int) -> pd.DataFrame: ...


def calculate_daily_momentum(
    daily_prices: pd.Series | pd.DataFrame, months: int
) -> pd.Series | pd.DataFrame:
    if not isinstance(daily_prices.index, pd.DatetimeIndex):
        raise TypeError("daily_prices index must be a DatetimeIndex.")
    if months <= 0:
        raise ValueError("months must be a positive integer.")
    if daily_prices.empty:
        return daily_prices.copy()

    sorted_prices = daily_prices.sort_index()
    target_dates = sorted_prices.index - pd.DateOffset(months=months)
    prev_prices = sorted_prices.reindex(target_dates, method="pad").to_numpy(dtype=float)
    return (sorted_prices / prev_prices) - 1.0


def calculate_daily_momentums(
    daily_prices: pd.Series | pd.DataFrame,
) -> dict[str, pd.Series | pd.DataFrame]:
    results: dict[str, pd.Series | pd.DataFrame] = {
        f"{months}M": calculate_daily_momentum(daily_prices, months)
        for months in MOMENTUM_MONTH_OFFSETS
    }
    avg = reduce(operator.add, results.values()) / float(len(MOMENTUM_MONTH_OFFSETS))
    results[MOMENTUM_AVG_KEY] = avg
    return results


def calculate_daily_average_momentum(
    daily_prices: pd.Series | pd.DataFrame,
) -> pd.Series | pd.DataFrame:
    return calculate_daily_momentums(daily_prices)[MOMENTUM_AVG_KEY]


def calculate_ema_crossovers(
    prices_df: pd.DataFrame | pd.Series,
) -> tuple[Any, Any, Any, Any, Any]:
    if len(prices_df) < 200:
        raise ValueError("prices_df must contain at least 200 data points.")
    ema5 = prices_df.ewm(span=5, adjust=False).mean()
    ema200 = prices_df.ewm(span=200, adjust=False).mean()

    curr_ema5 = ema5.iloc[-1]
    curr_ema200 = ema200.iloc[-1]
    prev_ema5 = ema5.iloc[-2]
    prev_ema200 = ema200.iloc[-2]

    up_break = (curr_ema5 > curr_ema200) & (prev_ema5 <= prev_ema200)
    down_break = (curr_ema5 < curr_ema200) & (prev_ema5 >= prev_ema200)
    up_keep = (curr_ema5 > curr_ema200) & ~up_break

    return curr_ema5, curr_ema200, up_break, down_break, up_keep


def calculate_macd_z(
    hist_df: pd.DataFrame | pd.Series, daily_prices_df: pd.DataFrame | pd.Series
) -> Any:
    if len(daily_prices_df) < 200:
        raise ValueError("daily_prices_df must contain at least 200 data points.")
    current_macd_hist = hist_df.iloc[-1]
    log_returns = np.log(daily_prices_df / daily_prices_df.shift(1))
    sigma_daily = log_returns.iloc[-200:].std()
    sigma_monthly = sigma_daily * np.sqrt(21)
    current_price = daily_prices_df.iloc[-1]
    scale = current_price * sigma_monthly
    return current_macd_hist / (scale + 1e-6)


def calculate_t_sigma(
    series: pd.Series, window: int = 200
) -> tuple[float, float, float, float, float]:
    if len(series) < window + 2:
        return 0.0, 0.0, 0.0, 0.0, 0.0

    log_prices = np.log(series.to_numpy(dtype=float))
    base = log_prices[-window:]

    try:
        df_fit, loc_fit, scale_fit = stats.t.fit(base)
    except Exception:  # noqa: BLE001 - return zero tuple when Student-t MLE fails to converge
        return 0.0, 0.0, 0.0, 0.0, 0.0

    current = float(log_prices[-1])
    t_score = (current - float(loc_fit)) / float(scale_fit)
    p_value = float(np.clip(stats.t.cdf(t_score, df=df_fit), 1e-15, 1 - 1e-15))
    real_z = float(stats.norm.ppf(p_value))
    base_std = float(np.std(base, ddof=1))
    raw_z = float((current - float(np.mean(base))) / base_std if base_std > 0 else 0.0)
    return real_z, raw_z, float(df_fit), float(loc_fit), float(scale_fit)


def calculate_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Vectorized Wilder's Relative Strength Index calculation."""
    if len(series) < period:
        return pd.Series(50.0, index=series.index)

    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()

    rs = avg_gain / (avg_loss + 1e-9)
    return pd.Series(100.0 - (100.0 / (1.0 + rs)), index=series.index)


def calculate_win_rate(prices_df: pd.DataFrame, lookback: int = 240) -> pd.Series:
    """Calculate Win Rate (percentage of positive return days) over a lookback window."""
    returns_df = prices_df.pct_change().iloc[-lookback:]
    valid_counts = returns_df.notna().sum().replace(0, np.nan)
    win_rate = (returns_df > 0).sum() / valid_counts
    return win_rate.fillna(0.0)


def calculate_win_loss_ratio(prices_df: pd.DataFrame, lookback: int = 240) -> pd.Series:
    """Calculate Win/Loss Ratio (avg gain / absolute avg loss) over a lookback window."""
    returns_df = prices_df.pct_change().iloc[-lookback:]
    avg_gain = returns_df.where(returns_df > 0).mean()
    avg_loss = returns_df.where(returns_df < 0).mean().abs()
    ratio = avg_gain / avg_loss
    return ratio.fillna(1.0).replace([np.inf, -np.inf], 1.0)


@overload
def calculate_bollinger_percent_b(
    data: pd.Series, window: int = 5, num_std: float = 2.0
) -> pd.Series: ...


@overload
def calculate_bollinger_percent_b(
    data: pd.DataFrame, window: int = 5, num_std: float = 2.0
) -> pd.DataFrame: ...


def calculate_bollinger_percent_b(
    data: pd.Series | pd.DataFrame, window: int = 5, num_std: float = 2.0
) -> pd.Series | pd.DataFrame:
    """Calculate Bollinger %B = (Price - Lower Band) / (Upper Band - Lower Band)."""
    sma = data.rolling(window=window).mean()
    std = data.rolling(window=window).std(ddof=0)
    upper = sma + num_std * std
    lower = sma - num_std * std
    band_width = upper - lower
    if isinstance(band_width, pd.DataFrame):
        return (data - lower) / band_width.replace(0, np.nan)
    return (data - lower) / pd.Series(band_width, index=data.index).replace(0, np.nan)


@overload
def calculate_rolling_percentile_rank(
    data: pd.Series, window: int = 50, min_periods: int | None = None
) -> pd.Series: ...


@overload
def calculate_rolling_percentile_rank(
    data: pd.DataFrame, window: int = 50, min_periods: int | None = None
) -> pd.DataFrame: ...


def calculate_rolling_percentile_rank(
    data: pd.Series | pd.DataFrame, window: int = 50, min_periods: int | None = None
) -> pd.Series | pd.DataFrame:
    """Calculate rolling percentile rank (0.0 to 1.0) over specified window."""

    def _rank_last(arr: np.ndarray[Any, np.dtype[np.float64]]) -> float:
        if np.isnan(arr).any():
            valid = arr[~np.isnan(arr)]
            if len(valid) == 0:
                return float("nan")
            arr = valid
        last_val = arr[-1]
        return float((arr <= last_val).sum()) / float(len(arr))

    return data.rolling(window=window, min_periods=min_periods).apply(_rank_last, raw=True)
