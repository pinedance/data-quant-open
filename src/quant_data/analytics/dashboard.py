from __future__ import annotations

import datetime
import json
import os
from concurrent.futures import ProcessPoolExecutor
from typing import Any

import numpy as np
import pandas as pd

from quant_data.analytics.metrics import (
    calculate_average_momentum,
    calculate_bollinger_percent_b,
    calculate_rolling_percentile_rank,
    calculate_rsi,
    calculate_t_sigma,
    calculate_win_loss_ratio,
    calculate_win_rate,
)
from quant_data.analytics.metrics import calculate_ema_crossovers as metrics_ema_crossovers
from quant_data.analytics.metrics import calculate_macd_z as metrics_macd_z
from quant_data.config import get_settings, resolve_dataset_path
from quant_data.storage.dates import to_timestamp


def calculate_ema_crossovers(
    price_series: pd.DataFrame | pd.Series,
) -> tuple[Any, ...]:
    if isinstance(price_series, pd.DataFrame):
        return metrics_ema_crossovers(price_series)

    if len(price_series) < 200:
        return "중립", 0.0, 0.0

    ema5_last, ema200_last, up_break, down_break, up_keep = metrics_ema_crossovers(price_series)
    if up_break:
        status = "상향 돌파"
    elif down_break:
        status = "하향 돌파"
    elif up_keep:
        status = "상향 유지"
    else:
        status = "하향 유지"

    return status, float(ema5_last), float(ema200_last)


def calculate_macd_z(
    hist_series: pd.DataFrame | pd.Series,
    daily_prices: pd.DataFrame | pd.Series | None,
) -> pd.Series | float:
    if daily_prices is None:
        ticker_name = getattr(hist_series, "name", "Unknown")
        raise ValueError(f"Ticker [{ticker_name}] daily_prices is completely missing.")
    if len(hist_series) == 0:
        raise ValueError("hist_series must not be empty.")
    if len(daily_prices) < 200:
        ticker_name = getattr(hist_series, "name", "Unknown")
        raise ValueError(
            f"Ticker [{ticker_name}] daily_prices must contain at least 200 data points "
            f"for volatility scaling (got {len(daily_prices)})."
        )

    res = metrics_macd_z(hist_series, daily_prices)
    if isinstance(res, pd.Series):
        return res
    return float(res)


def _process_t_sigma_single(
    args: tuple[str, pd.Series, str],
) -> tuple[str, float, float, float]:
    ticker, series_d, _ = args
    real_z, raw_z, df_fit, _loc_fit, _scale_fit = calculate_t_sigma(series_d)
    return ticker, real_z, raw_z, df_fit


class DashboardAnalyzer:
    def __init__(
        self,
        names_dict: dict[str, str],
        df_us_d: pd.DataFrame,
        df_us_m: pd.DataFrame,
        df_us_hist: pd.DataFrame,
        df_kr_d: pd.DataFrame,
        df_kr_m: pd.DataFrame,
        df_kr_hist: pd.DataFrame,
    ) -> None:
        self.names_dict = names_dict or self._load_names()
        self.df_us_d = df_us_d
        self.df_us_m = df_us_m
        self.df_us_hist = df_us_hist
        self.df_kr_d = df_kr_d
        self.df_kr_m = df_kr_m
        self.df_kr_hist = df_kr_hist

    def _load_names(self) -> dict[str, str]:
        names: dict[str, str] = {}
        settings = get_settings()
        source_dir = settings.paths.resolve(settings.base_dir).source

        kr_path = resolve_dataset_path(source_dir, settings.datasets.kr_listings)
        if kr_path is not None:
            try:
                with kr_path.open("r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                if "Co" in data:
                    for item in data["Co"]:
                        cd = str(item["cd"])
                        clean_cd = cd.removeprefix("A")
                        names[clean_cd] = item["nm"]
            except Exception as e:  # noqa: BLE001 - optional metadata load falls back to tickers
                print(f"Error loading KR stocklist: {e}")

        us_path = resolve_dataset_path(source_dir, settings.datasets.us_listings)
        if us_path is not None:
            try:
                with us_path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                if "Co" in data:
                    for item in data["Co"]:
                        names[item["cd"]] = item["nm"]
            except Exception as e:  # noqa: BLE001 - optional metadata load falls back to tickers
                print(f"Error loading US stocklist: {e}")

        return names

    def analyze(self) -> dict[str, Any]:
        analytics_cfg = get_settings().analytics
        rsi_period = analytics_cfg.rsi_period
        rsi_signal_period = analytics_cfg.rsi_signal_period

        tip_momentum = 0.0
        if "TIP" in self.df_us_m.columns:
            tip_series = calculate_average_momentum(self.df_us_m.loc[:, ["TIP"]])
            tip_momentum = float(tip_series.iloc[0])

        us_metrics = (
            calculate_average_momentum(self.df_us_m),
            *calculate_ema_crossovers(self.df_us_d),
            calculate_macd_z(self.df_us_hist, self.df_us_d),
            calculate_win_rate(self.df_us_d, 240),
            calculate_win_loss_ratio(self.df_us_d, 240),
        )
        kr_metrics = (
            calculate_average_momentum(self.df_kr_m),
            *calculate_ema_crossovers(self.df_kr_d),
            calculate_macd_z(self.df_kr_hist, self.df_kr_d),
            calculate_win_rate(self.df_kr_d, 240),
            calculate_win_loss_ratio(self.df_kr_d, 240),
        )

        tasks: list[tuple[str, pd.Series, str]] = []
        for ticker in self.df_us_d.columns:
            tasks.append((str(ticker), pd.Series(self.df_us_d[ticker]).dropna(), "US"))
        for col in self.df_kr_d.columns:
            ticker = str(col).removeprefix("A")
            tasks.append((ticker, pd.Series(self.df_kr_d[col]).dropna(), "KR"))

        t_sigma_results: dict[str, tuple[float, float, float]] = {}
        if tasks:
            max_workers = os.cpu_count() or 4
            with ProcessPoolExecutor(max_workers=max_workers) as executor:
                for ticker, real_z, raw_z, df_fit in executor.map(_process_t_sigma_single, tasks):
                    t_sigma_results[ticker] = (real_z, raw_z, df_fit)

        ticker_stats: list[dict[str, Any]] = []
        up_breakouts: list[dict[str, Any]] = []
        down_breakouts: list[dict[str, Any]] = []
        macd_positive: list[dict[str, Any]] = []

        def assemble_results(
            df_d: pd.DataFrame,
            df_hist: pd.DataFrame,
            metrics: tuple[Any, ...],
            region: str,
        ) -> None:
            (
                avg_mom,
                ema5_last,
                ema200_last,
                up_break,
                down_break,
                up_keep,
                macd_z,
                win_rates,
                win_loss_ratios,
            ) = metrics
            last_hist = df_hist.iloc[-1]

            for col in df_d.columns:
                ticker = col[1:] if (region == "KR" and col.startswith("A")) else col
                name = self.names_dict.get(ticker, ticker)
                real_z, raw_z, df_fit = t_sigma_results.get(ticker, (0.0, 0.0, 0.0))

                if up_break[col]:
                    status = "상향 돌파"
                elif down_break[col]:
                    status = "하향 돌파"
                elif up_keep[col]:
                    status = "상향 유지"
                else:
                    status = "하향 유지"

                stat_entry = {
                    "ticker": ticker,
                    "name": name,
                    "region": region,
                    "t_sigma": round(real_z, 2),
                    "raw_z": round(raw_z, 2),
                    "df": round(df_fit, 2),
                    "avg_mom": round(float(avg_mom[col]) * 100, 2),
                    "ema005": round(float(ema5_last[col]), 2),
                    "ema200": round(float(ema200_last[col]), 2),
                    "status": status,
                    "macd_z": round(float(macd_z[col]), 2),
                    "macd_hist": round(float(last_hist[col]), 2),
                    "win_rate": round(float(win_rates[col]), 4),
                    "win_loss_ratio": round(float(win_loss_ratios[col]), 4),
                }
                ticker_stats.append(stat_entry)

                if status == "상향 돌파":
                    up_breakouts.append(stat_entry)
                elif status == "하향 돌파":
                    down_breakouts.append(stat_entry)

                if float(last_hist[col]) > 0:
                    macd_positive.append(
                        {
                            "ticker": ticker,
                            "name": name,
                            "region": region,
                            "macd_hist": round(float(last_hist[col]), 2),
                            "macd_z": round(float(macd_z[col]), 2),
                        }
                    )

        assemble_results(self.df_us_d, self.df_us_hist, us_metrics, "US")
        assemble_results(self.df_kr_d, self.df_kr_hist, kr_metrics, "KR")
        ticker_stats.sort(key=lambda x: x["t_sigma"], reverse=True)

        rsi_extremes: list[dict[str, Any]] = []

        def calculate_rsi_metrics(df_d: pd.DataFrame, df_m: pd.DataFrame, region: str) -> None:
            for col in df_d.columns:
                ticker = col[1:] if (region == "KR" and col.startswith("A")) else col
                name = self.names_dict.get(ticker, ticker)
                m_series = pd.Series(df_m[col]).dropna()
                d_series = pd.Series(df_d[col]).dropna()
                if m_series.empty or d_series.empty:
                    continue
                last_m_date = to_timestamp(m_series.index[-1])
                last_d_date = to_timestamp(d_series.index[-1])
                if last_d_date > last_m_date:
                    appended_val = pd.Series([d_series.iloc[-1]], index=[d_series.index[-1]])
                    merged_series = pd.Series(pd.concat([m_series, appended_val]))
                else:
                    merged_series = m_series

                rsi_series = calculate_rsi(merged_series, period=rsi_period)
                rsi_signal_series = rsi_series.ewm(span=rsi_signal_period, adjust=False).mean()
                val_rsi = float(rsi_series.iloc[-1])
                val_rsi_signal = float(rsi_signal_series.iloc[-1])
                rsi_extremes.append(
                    {
                        "ticker": ticker,
                        "name": name,
                        "region": region,
                        "rsi": round(val_rsi, 2),
                        "rsi_signal": round(val_rsi_signal, 2),
                        "rsi_diff": round(val_rsi - val_rsi_signal, 2),
                    }
                )

        calculate_rsi_metrics(self.df_us_d, self.df_us_m, "US")
        calculate_rsi_metrics(self.df_kr_d, self.df_kr_m, "KR")
        rsi_extremes.sort(key=lambda x: x["rsi"], reverse=True)

        macro_rotation: list[dict[str, Any]] = []

        def compute_macro_rotation(df_m: pd.DataFrame, region: str) -> None:
            if len(df_m) < 50:
                return
            mom_curr = calculate_average_momentum(df_m)
            mom_prev = calculate_average_momentum(df_m.iloc[:-1])

            pct_b = calculate_bollinger_percent_b(df_m, window=5, num_std=2.0)
            pct_rank = (calculate_rolling_percentile_rank(pct_b, window=50) - 0.5) * 2.0

            y_curr = pct_rank.iloc[-1]
            y_prev = pct_rank.iloc[-2]

            for col in df_m.columns:
                ticker = col[1:] if (region == "KR" and col.startswith("A")) else col
                name = self.names_dict.get(ticker, ticker)

                val_x = float(mom_curr[col]) * 100
                val_prev_x = float(mom_prev[col]) * 100
                val_y = float(y_curr[col])
                val_prev_y = float(y_prev[col])

                macro_rotation.append(
                    {
                        "ticker": ticker,
                        "name": name,
                        "region": region,
                        "x": round(val_x, 2) if not np.isnan(val_x) else 0.0,
                        "y": round(val_y, 4) if not np.isnan(val_y) else 0.0,
                        "prev_x": round(val_prev_x, 2) if not np.isnan(val_prev_x) else 0.0,
                        "prev_y": round(val_prev_y, 4) if not np.isnan(val_prev_y) else 0.0,
                    }
                )

        compute_macro_rotation(self.df_us_m, "US")
        compute_macro_rotation(self.df_kr_m, "KR")

        us_date = (
            to_timestamp(self.df_us_d.index[-1]).strftime("%Y-%m-%d")
            if not self.df_us_d.empty
            else ""
        )
        kr_date = (
            to_timestamp(self.df_kr_d.index[-1]).strftime("%Y-%m-%d")
            if not self.df_kr_d.empty
            else ""
        )

        return {
            "base_dates": {"US": us_date, "KR": kr_date},
            "market_regime": {
                "tip_momentum": round(tip_momentum * 100, 2),
                "status": "Bullish" if tip_momentum > 0 else "Bearish",
            },
            "trend_breakouts": {
                "up_breakouts": up_breakouts,
                "down_breakouts": down_breakouts,
            },
            "monthly_momentum": macd_positive,
            "valuation_extremes": ticker_stats,
            "rsi_extremes": rsi_extremes,
            "macro_rotation": macro_rotation,
            "data_quality_status": [],
            "last_updated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }


__all__ = [
    "DashboardAnalyzer",
    "calculate_average_momentum",
    "calculate_ema_crossovers",
    "calculate_macd_z",
    "calculate_t_sigma",
]
