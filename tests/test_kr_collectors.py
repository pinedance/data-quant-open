from unittest.mock import patch

import pandas as pd
import pytest

from quant_data.collectors import indicators, prices
from quant_data.config import DailyMarketSpec
from quant_data.providers import yahoo
from quant_data.providers.ecos import EcosApiError


def test_normalize_prev_price_columns_strips_leading_a():
    df = pd.DataFrame(
        {"A091170": [100.0, 101.0], "A464470": [200.0, 201.0], "069500": [300.0, 301.0]},
        index=pd.date_range("2026-11-09", periods=2),
    )

    normalized = prices.normalize_kr_price_columns(df)

    assert list(normalized.columns) == ["091170", "464470", "069500"]
    assert normalized["091170"].iloc[-1] == 101.0


def test_normalize_prev_price_columns_handles_empty_df():
    empty = pd.DataFrame()
    normalized = prices.normalize_kr_price_columns(empty)
    assert normalized.empty


def test_fetch_prices_matches_normalized_kr_fallback():
    idx = pd.date_range("2026-11-09", periods=2)
    raw_prev = pd.DataFrame({"A091170": [14120.0, 14210.0]}, index=idx)
    prev_price = prices.normalize_kr_price_columns(raw_prev)

    with patch(
        "quant_data.collectors.prices.fetch_price_series", side_effect=RuntimeError("network error")
    ):
        df, warning_msg = prices.fetch_prices_batch(["091170"], "2026-01-01", prev_price, "krx")

    assert list(df.columns) == ["091170"]
    assert df["091170"].tolist() == [14120.0, 14210.0]
    assert warning_msg is not None
    assert "fallback 1" in warning_msg


def test_get_yahoo_price_df_formats_schema_and_deduplicates():
    idx = pd.to_datetime(["2026-11-04", "2026-11-05", "2026-11-05", "2026-11-06"])
    mock_raw = pd.DataFrame({"Close": [88.1234, 90.001, 90.526, 90.83]}, index=idx)

    with patch.object(yahoo, "fetch_price_history", return_value=mock_raw) as mock_dl:
        result = yahoo.fetch_daily_market_series("CL=F", years=1)

    mock_dl.assert_called_once()
    call_args, _call_kwargs = mock_dl.call_args
    assert call_args[0] == "CL=F"
    assert list(result.columns) == ["closePrice"]
    assert result.index.name == "localDate"
    assert list(result.index) == ["20261104", "20261105", "20261106"]
    assert result["closePrice"].tolist() == [88.12, 90.53, 90.83]


def test_fetch_indicator_df_dispatches_by_source():
    yahoo_df = pd.DataFrame({"closePrice": [80.64]}, index=pd.Index(["20261231"], name="localDate"))
    naver_df = pd.DataFrame(
        {"closePrice": [1339.5]}, index=pd.Index(["20261231"], name="localDate")
    )

    with (
        patch.object(indicators.yahoo, "fetch_daily_market_series", return_value=yahoo_df) as m_yh,
        patch.object(indicators.naver, "fetch_chart_series", return_value=naver_df) as m_nv,
    ):
        res_yahoo = indicators.fetch_daily_market_indicator(
            DailyMarketSpec(name="원유|WTI", provider="yahoo", ticker="CL=F")
        )
        res_naver = indicators.fetch_daily_market_indicator(
            DailyMarketSpec(
                name="환율|달러원",
                provider="naver",
                url="https://example.com",
                keys=("result", "priceInfos"),
            )
        )

    m_yh.assert_called_once_with("CL=F")
    m_nv.assert_called_once_with("https://example.com", ("result", "priceInfos"))
    assert res_yahoo.equals(yahoo_df)
    assert res_naver.equals(naver_df)


def test_merge_naver_and_yahoo_matches_markets_schema():
    naver_df = pd.DataFrame(
        {"closePrice": [1342.5, 1363.5]},
        index=pd.Index(["20261104", "20261106"], name="localDate"),
    )
    yahoo_df = pd.DataFrame(
        {"closePrice": [88.12, 90.53, 90.83]},
        index=pd.Index(["20261104", "20261105", "20261106"], name="localDate"),
    )

    merged = pd.concat([naver_df, yahoo_df], axis=1)
    merged.columns = ["환율|달러원", "원유|WTI"]
    merged.index = pd.to_datetime(merged.index, format="%Y%m%d")
    merged.index.name = "localDate"
    merged = merged.sort_index().astype("float64")

    assert merged.index.name == "localDate"
    assert isinstance(merged.index, pd.DatetimeIndex)
    assert list(merged.columns) == ["환율|달러원", "원유|WTI"]
    assert merged.dtypes.to_dict() == {"환율|달러원": "float64", "원유|WTI": "float64"}
    assert merged.loc[pd.Timestamp("2026-11-05"), "원유|WTI"] == 90.53
    assert pd.isna(merged.loc[pd.Timestamp("2026-11-05"), "환율|달러원"])


def test_collect_kr_monthly_macro_saves_monthly_when_quarterly_empty(tmp_path, monkeypatch):
    class _FakeEcos:
        def get_statistic_search(
            self,
            table_code,
            cycle,
            start_date,
            end_date,
            item_code1,
            item_code2=None,
        ):
            if cycle == "Q":
                return None
            return pd.DataFrame({"시점": ["202610", "202611"], "값": [1.0, 2.0]})

    monkeypatch.setattr(indicators, "_require_ecos_client", lambda: _FakeEcos())
    monkeypatch.setattr("quant_data.storage.io.get_output_root", lambda: tmp_path)

    out_m, out_q = indicators.collect_kr_monthly_macro()

    assert out_m == tmp_path / "macro/kr/indicators/monthly/core.tsv"
    assert out_m.exists()
    assert out_q is None
    df_m = pd.read_csv(out_m, sep="\t", index_col=0, header=0)
    assert df_m.shape == (2, 23)


def test_collect_kr_monthly_macro_raises_on_ecos_auth_error(tmp_path, monkeypatch):
    class _AuthFailEcos:
        def get_statistic_search(self, **_kwargs):
            raise EcosApiError("INFO-100", "인증키가 유효하지 않습니다.")

    monkeypatch.setattr(indicators, "_require_ecos_client", lambda: _AuthFailEcos())
    monkeypatch.setattr("quant_data.storage.io.get_output_root", lambda: tmp_path)

    with pytest.raises(EcosApiError) as exc_info:
        indicators.collect_kr_monthly_macro()

    assert exc_info.value.is_auth_error is True


def test_collect_kr_monthly_macro_quarterly_retry_skips_duplicate_close_q(tmp_path, monkeypatch):
    quarterly_calls: list[str] = []

    class _FakeEcos:
        def get_statistic_search(
            self,
            table_code,
            cycle,
            start_date,
            end_date,
            item_code1,
            item_code2=None,
        ):
            if cycle == "Q":
                quarterly_calls.append(end_date)
                if len(quarterly_calls) in (1, 3):
                    return None
                return pd.DataFrame({"시점": ["2026Q2", "2026Q3"], "값": [100.0, 101.0]})
            return pd.DataFrame({"시점": ["202610", "202611"], "값": [1.0, 2.0]})

    monkeypatch.setattr(indicators, "_require_ecos_client", lambda: _FakeEcos())
    monkeypatch.setattr("quant_data.storage.io.get_output_root", lambda: tmp_path)

    out_m, out_q = indicators.collect_kr_monthly_macro()

    assert out_m.exists()
    assert out_q is not None and out_q.exists()
    # Two quarterly specs (GDP, GNI): each probes close_q once, then immediately steps back.
    assert len(quarterly_calls) == 4
    first_close_q = quarterly_calls[0]
    expected_prev_q = indicators._step_back_quarter(first_close_q)
    assert quarterly_calls == [first_close_q, expected_prev_q, first_close_q, expected_prev_q]
    df_q = pd.read_csv(out_q, sep="\t", index_col=0, header=0)
    assert list(df_q.columns) == ["GDP|명목", "GNI|명목"]


def test_warn_stale_monthly_series_flags_discontinued_column(capsys):
    df = pd.DataFrame(
        {
            "fresh": [1.0, 2.0, 3.0],
            "lagging_ok": [1.0, 2.0, float("nan")],
            "stale": [1.0, float("nan"), float("nan")],
        },
        index=pd.Index(["200409", "202610", "202701"]),
    )

    stale = indicators._warn_stale_monthly_series(df, max_lag_months=6)

    captured = capsys.readouterr()
    assert stale == ["stale"]
    assert "stale" in captured.out
    assert "200409" in captured.out
    assert "fresh" not in captured.out
    assert "lagging_ok" not in captured.out
