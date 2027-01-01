from unittest.mock import patch

import pytest

from quant_data.cli import main


def test_cli_collect_listings_dispatch():
    with patch("quant_data.cli.collect_listings") as mock_fn:
        rc = main(["collect", "listings", "--market", "kr"])
    assert rc == 0
    mock_fn.assert_called_once_with(market="kr")


def test_cli_collect_prices_dispatch():
    with patch("quant_data.cli.collect_prices") as mock_fn:
        rc = main(["collect", "prices", "--market", "kr", "--include-recent"])
    assert rc == 0
    mock_fn.assert_called_once_with(market="kr", include_recent=True)


def test_cli_collect_indicators_dispatch():
    with patch("quant_data.cli.collect_indicators") as mock_fn:
        rc = main(["collect", "indicators", "--scope", "markets"])
    assert rc == 0
    mock_fn.assert_called_once_with(scope="markets")


def test_cli_collect_stats_dispatch():
    with patch("quant_data.cli.collect_trading_days") as mock_fn:
        rc = main(["collect", "stats"])
    assert rc == 0
    mock_fn.assert_called_once_with()


def test_cli_build_site_dispatch():
    with patch("quant_data.cli.build_site") as mock_fn:
        rc = main(["build", "site", "--no-message"])
    assert rc == 0
    mock_fn.assert_called_once_with(no_message=True)


def test_cli_rejects_invalid_scope():
    with pytest.raises(SystemExit):
        main(["collect", "indicators", "--scope", "invalid"])
