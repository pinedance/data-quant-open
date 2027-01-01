import pandas as pd
import pytest

from quant_data.analytics.metrics import (
    calculate_macd,
    calculate_win_loss_ratio,
    calculate_win_rate,
    get_price_status,
    process_price_status,
)


def test_calculate_macd():
    prices = pd.Series([10.0 + i for i in range(50)])
    macd_line, macd_hist = calculate_macd(prices, fast=12, slow=26, signal=9)
    assert len(macd_line) == 50
    assert len(macd_hist) == 50
    assert not macd_line.isna().all()


def test_get_price_status_insufficient_data():
    prices = pd.Series([100.0] * 50)
    rst = get_price_status("TEST", prices)
    assert rst is not None
    assert rst["status"] == "데이터부족"
    assert rst["sigma"] == 0.0


def test_get_price_status_flat_price():
    prices = pd.Series([100.0] * 250)
    rst = get_price_status("TEST", prices)
    assert rst is not None
    assert rst["status"] == "중립"
    assert rst["sigma"] == 0.0


def test_get_price_status_sufficient_data():
    prices = pd.Series([100.0] * 249 + [120.0])
    rst = get_price_status("TEST", prices)
    assert rst is not None
    assert "상향" in rst["status"] or rst["status"] == "중립"


def test_process_price_status(capsys):
    prices1 = pd.Series([100.0] * 250)
    prices2 = pd.Series([100.0] * 50)
    tickers = ["TEST1", "TEST2"]
    data: list[pd.Series | pd.DataFrame] = [prices1, prices2]

    results = process_price_status(tickers, data)
    assert len(results) == 2
    assert results[0]["ticker"] == "TEST1"
    assert results[1]["ticker"] == "TEST2"

    with pytest.raises(ValueError, match="길이가 다릅니다"):
        process_price_status(["TEST1"], [prices1, prices2])

    bad_df = pd.DataFrame({"col1": [1, 2], "col2": [3, 4]})
    results2 = process_price_status(["TEST_BAD"], [bad_df])
    assert len(results2) == 0
    captured = capsys.readouterr()
    assert "Error processing status for TEST_BAD" in captured.out


def test_calculate_win_rate_and_ratio():
    prices = pd.DataFrame(
        {
            "A": [100.0 * (1.01**i) for i in range(250)],
            "B": [100.0 if i % 2 == 0 else 99.0 for i in range(250)],
        }
    )

    win_rates = calculate_win_rate(prices, lookback=240)
    ratios = calculate_win_loss_ratio(prices, lookback=240)

    assert len(win_rates) == 2
    assert len(ratios) == 2
    assert win_rates["A"] == 1.0
    assert win_rates["B"] > 0.4
    assert ratios["A"] == 1.0
