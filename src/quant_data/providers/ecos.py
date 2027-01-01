# Adapted from PublicDataReader ECOS client (Feb 2025 API fix: avoid duplicating params in URL).
# REF: https://github.com/WooilJeong/PublicDataReader/blob/main/PublicDataReader/ecos/ecos.py
from __future__ import annotations

import pandas as pd
import requests
import urllib3
from urllib3.exceptions import InsecureRequestWarning

urllib3.disable_warnings(InsecureRequestWarning)

_ECOS_PAGE_START = "1"
_ECOS_PAGE_END = "99999"
_ECOS_KEY_STATS_LIMIT = "100"

_TRANSLATE_DICT: dict[str, str] = {
    "P_STAT_CODE": "상위통계표코드",
    "STAT_CODE": "통계표코드",
    "STAT_NAME": "통계명",
    "CYCLE": "시점",
    "SRCH_YN": "검색가능여부",
    "ORG_NAME": "출처",
    "WORD": "용어",
    "CONTENT": "용어설명",
    "GRP_CODE": "항목그룹코드",
    "GRP_NAME": "항목그룹명",
    "ITEM_CODE": "통계항목코드",
    "ITEM_NAME": "통계항목명",
    "P_ITEM_CODE": "상위통계항목코드",
    "P_ITEM_NAME": "상위통계항목명",
    "START_TIME": "수록시작일자",
    "END_TIME": "수록종료일자",
    "DATA_CNT": "자료수",
    "UNIT_NAME": "단위",
    "WEIGHT": "가중치",
    "ITEM_CODE1": "통계항목코드1",
    "ITEM_NAME1": "통계항목명1",
    "ITEM_CODE2": "통계항목코드2",
    "ITEM_NAME2": "통계항목명2",
    "ITEM_CODE3": "통계항목코드3",
    "ITEM_NAME3": "통계항목명3",
    "ITEM_CODE4": "통계항목코드4",
    "ITEM_NAME4": "통계항목명4",
    "TIME": "시점",
    "DATA_VALUE": "값",
    "CLASS_NAME": "통계그룹명",
    "KEYSTAT_NAME": "통계명",
    "LVL": "레벨",
    "P_CONT_CODE": "상위통계항목코드",
    "CONT_CODE": "통계항목코드",
    "CONT_NAME": "통계항목명",
    "META_DATA": "메타데이터",
}


class Ecos:
    """Bank of Korea ECOS Open API client."""

    def __init__(self, service_key: str) -> None:
        if not service_key or not service_key.strip():
            raise ValueError("ECOS service_key must be a non-empty string.")
        self.service_key = service_key
        self.base_url = "http://ecos.bok.or.kr/api"
        self.session = requests.Session()

    def _fetch_rows(
        self,
        params: dict[str, str],
        root_key: str,
        *,
        pass_params: bool = True,
        translate: bool = True,
    ) -> pd.DataFrame | None:
        query_params = "/".join(params.values())
        url = f"{self.base_url}/{query_params}"
        if pass_params:
            res = self.session.get(url, params=params, verify=False, timeout=10)
        else:
            res = self.session.get(url, verify=False, timeout=10)
        res.raise_for_status()
        res_json = res.json()
        result_meta = res_json.get("RESULT")
        if result_meta and result_meta.get("MESSAGE"):
            print(result_meta.get("MESSAGE"))
            return None
        df = pd.DataFrame(res_json[root_key]["row"])
        if translate:
            df = self.translate(df)
        return df

    def get_statistic_table_list(
        self, table_code: str | None = None, translate: bool = True
    ) -> pd.DataFrame | None:
        params = {
            "서비스명": "StatisticTableList",
            "인증키": self.service_key,
            "요청유형": "json",
            "언어구분": "kr",
            "요청시작건수": _ECOS_PAGE_START,
            "요청종료건수": _ECOS_PAGE_END,
            "통계표코드": "" if table_code is None else table_code,
        }
        return self._fetch_rows(params, "StatisticTableList", translate=translate)

    def get_statistic_word(self, term: str, translate: bool = True) -> pd.DataFrame | None:
        params = {
            "서비스명": "StatisticWord",
            "인증키": self.service_key,
            "요청유형": "json",
            "언어구분": "kr",
            "요청시작건수": _ECOS_PAGE_START,
            "요청종료건수": _ECOS_PAGE_END,
            "용어": term,
        }
        return self._fetch_rows(params, "StatisticWord", translate=translate)

    def get_statistic_item_list(
        self, table_code: str, translate: bool = True
    ) -> pd.DataFrame | None:
        params = {
            "서비스명": "StatisticItemList",
            "인증키": self.service_key,
            "요청유형": "json",
            "언어구분": "kr",
            "요청시작건수": _ECOS_PAGE_START,
            "요청종료건수": _ECOS_PAGE_END,
            "통계표코드": table_code,
        }
        return self._fetch_rows(params, "StatisticItemList", translate=translate)

    def get_statistic_search(
        self,
        table_code: str,
        cycle: str,
        start_date: str,
        end_date: str,
        item_code1: str | None = None,
        item_code2: str | None = None,
        item_code3: str | None = None,
        item_code4: str | None = None,
        translate: bool = True,
    ) -> pd.DataFrame | None:
        params = {
            "서비스명": "StatisticSearch",
            "인증키": self.service_key,
            "요청유형": "json",
            "언어구분": "kr",
            "요청시작건수": _ECOS_PAGE_START,
            "요청종료건수": _ECOS_PAGE_END,
            "통계표코드": table_code,
            "주기": cycle,
            "검색시작일자": start_date,
            "검색종료일자": end_date,
            "통계항목코드1": "?" if item_code1 is None else item_code1,
            "통계항목코드2": "?" if item_code2 is None else item_code2,
            "통계항목코드3": "?" if item_code3 is None else item_code3,
            "통계항목코드4": "?" if item_code4 is None else item_code4,
        }
        return self._fetch_rows(params, "StatisticSearch", pass_params=False, translate=translate)

    def get_key_statistic_list(self, translate: bool = True) -> pd.DataFrame | None:
        params = {
            "서비스명": "KeyStatisticList",
            "인증키": self.service_key,
            "요청유형": "json",
            "언어구분": "kr",
            "요청시작건수": _ECOS_PAGE_START,
            "요청종료건수": _ECOS_KEY_STATS_LIMIT,
        }
        return self._fetch_rows(params, "KeyStatisticList", translate=translate)

    def get_statistic_meta(self, data_name: str, translate: bool = True) -> pd.DataFrame | None:
        params = {
            "서비스명": "StatisticMeta",
            "인증키": self.service_key,
            "요청유형": "json",
            "언어구분": "kr",
            "요청시작건수": _ECOS_PAGE_START,
            "요청종료건수": _ECOS_PAGE_END,
            "데이터명": data_name,
        }
        return self._fetch_rows(params, "StatisticMeta", translate=translate)

    def translate(self, df: pd.DataFrame) -> pd.DataFrame:
        return df.rename(columns=_TRANSLATE_DICT)
