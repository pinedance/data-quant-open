from unittest.mock import patch

import pandas as pd
import pytest

from quant_data.collectors.prices import fetch_prices_batch
from quant_data.config import SheetSpec
from quant_data.providers.gsheets import fetch_sheet_tickers
from quant_data.providers.yahoo import fetch_price_history


def test_fetch_tickers_raises_runtime_error_on_empty():
    spec = SheetSpec(sheet_id="dummy-id", sheet_name="TICKERS_REQ")
    with patch("pandas.read_csv", side_effect=Exception("Simulated network/file error")):
        with pytest.raises(RuntimeError) as excinfo:
            fetch_sheet_tickers(spec)
        assert "티커 목록 로드 실패" in str(excinfo.value)


def test_fetch_tickers_success():
    spec = SheetSpec(sheet_id="dummy-id", sheet_name="TICKERS_REQ")
    with patch("pandas.read_csv") as mock_read_csv:
        mock_read_csv.return_value = pd.DataFrame({"TICKER": ["AAPL", "MSFT", "AAPL"]})
        tickers = fetch_sheet_tickers(spec)
        assert tickers == ["AAPL", "MSFT"]


def test_fetch_prices_success():
    tickers = ["AAPL", "MSFT"]
    start_date = "2026-01-01"
    old_data = pd.DataFrame()

    with patch("quant_data.collectors.prices.fetch_price_series") as mock_get_data:
        idx = pd.date_range("2026-01-01", "2026-01-05")
        mock_get_data.side_effect = [
            pd.Series([100, 101, 102, 103, 104], index=idx, name="AAPL"),
            pd.Series([200, 201, 202, 203, 204], index=idx, name="MSFT"),
        ]

        df, warning_msg = fetch_prices_batch(tickers, start_date, old_data)

        assert isinstance(df, pd.DataFrame)
        assert list(df.columns) == ["AAPL", "MSFT"]
        assert warning_msg is None


def test_fetch_prices_warning():
    tickers = ["AAPL", "MSFT", "GOOG"]
    start_date = "2026-01-01"
    old_data = pd.DataFrame()

    with patch("quant_data.collectors.prices.fetch_price_series") as mock_get_data:
        idx = pd.date_range("2026-01-01", "2026-01-05")
        mock_get_data.side_effect = [
            pd.Series([100, 101, 102, 103, 104], index=idx, name="AAPL"),
            Exception("Download failed"),
            Exception("Download failed"),
        ]

        with patch(
            "quant_data.collectors.prices.select_column_by_name",
            return_value=pd.Series(dtype=float),
        ):
            df, warning_msg = fetch_prices_batch(tickers, start_date, old_data)

            assert isinstance(df, pd.DataFrame)
            assert list(df.columns) == ["AAPL"]
            assert warning_msg is not None
            assert "성공" in warning_msg


def test_download_with_retry_raises_exception_on_failure():
    with patch("quant_data.providers.yahoo.yf.Ticker") as mock_ticker:
        mock_ticker.return_value.history.side_effect = Exception("API error")
        with pytest.raises(RuntimeError) as excinfo:
            fetch_price_history("INVALID", max_retries=2, delay=0.01)
        assert "다운로드 실패" in str(excinfo.value)
