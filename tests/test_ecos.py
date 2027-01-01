from __future__ import annotations

from unittest.mock import MagicMock

import pytest
import requests

from quant_data.providers.ecos import Ecos, EcosApiError


def _make_response(payload: object) -> MagicMock:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = payload
    return resp


def test_ecos_uses_https_path_only_without_verify_false():
    api = Ecos("TEST_SECRET_KEY")
    session_get = MagicMock(
        side_effect=[
            _make_response({"StatisticSearch": {"row": [{"TIME": "202611", "DATA_VALUE": "1.5"}]}}),
            _make_response(
                {"StatisticTableList": {"row": [{"STAT_CODE": "817Y002", "STAT_NAME": "시장금리"}]}}
            ),
            _make_response(
                {"StatisticItemList": {"row": [{"ITEM_CODE": "1400", "ITEM_NAME": "GDP"}]}}
            ),
        ]
    )
    api.session.get = session_get  # type: ignore[method-assign]

    df_search = api.get_statistic_search("817Y002", "D", "20261101", "20261102", "010200000")
    df_tables = api.get_statistic_table_list()
    df_items = api.get_statistic_item_list("200Y103")

    assert df_search is not None and list(df_search.columns) == ["시점", "값"]
    assert df_tables is not None and df_tables.loc[0, "통계표코드"] == "817Y002"
    assert df_items is not None and df_items.loc[0, "통계항목코드"] == "1400"

    assert api.base_url == "https://ecos.bok.or.kr/api"
    for call in session_get.call_args_list:
        url = call.args[0]
        kwargs = call.kwargs
        assert url.startswith("https://ecos.bok.or.kr/api/")
        assert "//" not in url.removeprefix("https://")
        assert "params" not in kwargs
        assert kwargs.get("verify") is not False


def test_ecos_info_200_returns_none():
    api = Ecos("TEST_SECRET_KEY")
    api.session.get = MagicMock(  # type: ignore[method-assign]
        return_value=_make_response(
            {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}
        )
    )

    assert api.get_statistic_search("200Y003", "Q", "2003Q1", "2026Q3", "1400") is None


def test_ecos_info_100_raises_auth_error():
    api = Ecos("TEST_SECRET_KEY")
    api.session.get = MagicMock(  # type: ignore[method-assign]
        return_value=_make_response(
            {"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}}
        )
    )

    with pytest.raises(EcosApiError) as exc_info:
        api.get_statistic_table_list("817Y002")

    assert exc_info.value.code == "INFO-100"
    assert exc_info.value.is_auth_error is True


def test_ecos_retries_transient_error_and_succeeds():
    api = Ecos("TEST_SECRET_KEY", max_retries=2, retry_backoff=0)
    session_get = MagicMock(
        side_effect=[
            _make_response({"RESULT": {"CODE": "ERROR-600", "MESSAGE": "DB Connection Error"}}),
            _make_response(
                {"StatisticSearch": {"row": [{"TIME": "202611", "DATA_VALUE": "42.0"}]}}
            ),
        ]
    )
    api.session.get = session_get  # type: ignore[method-assign]

    df = api.get_statistic_search("161Y005", "M", "202611", "202611", "BBHS00")

    assert df is not None
    assert df.loc[0, "값"] == "42.0"
    assert session_get.call_count == 2


def test_ecos_exhausted_transient_error_raises():
    api = Ecos("TEST_SECRET_KEY", max_retries=2, retry_backoff=0)
    session_get = MagicMock(
        return_value=_make_response(
            {"RESULT": {"CODE": "ERROR-600", "MESSAGE": "DB Connection Error"}}
        )
    )
    api.session.get = session_get  # type: ignore[method-assign]

    with pytest.raises(EcosApiError) as exc_info:
        api.get_statistic_search("161Y005", "M", "202611", "202611", "BBHS00")

    assert exc_info.value.code == "ERROR-600"
    assert session_get.call_count == 3


def test_ecos_connection_error_redacts_service_key_and_drops_cause():
    secret = "SUPER_SECRET_ECOS_KEY_123"
    api = Ecos(secret, max_retries=0, retry_backoff=0)
    api.session.get = MagicMock(  # type: ignore[method-assign]
        side_effect=requests.ConnectionError(
            f"Failed to connect to https://ecos.bok.or.kr/api/StatisticSearch/{secret}/json"
        )
    )

    with pytest.raises(EcosApiError) as exc_info:
        api.get_statistic_search("817Y002", "D", "20261101", "20261102", "010200000")

    assert secret not in str(exc_info.value)
    assert "***" in str(exc_info.value)
    assert exc_info.value.__cause__ is None


def test_ecos_warns_on_truncated_response(capsys):
    api = Ecos("TEST_SECRET_KEY")
    api.session.get = MagicMock(  # type: ignore[method-assign]
        return_value=_make_response(
            {
                "StatisticSearch": {
                    "list_total_count": 100005,
                    "row": [{"TIME": "202611", "DATA_VALUE": "1.0"}],
                }
            }
        )
    )

    df = api.get_statistic_search("817Y002", "D", "20261101", "20261102", "010200000")

    captured = capsys.readouterr()
    assert df is not None and len(df) == 1
    assert "truncated" in captured.out
    assert "1/100005" in captured.out
