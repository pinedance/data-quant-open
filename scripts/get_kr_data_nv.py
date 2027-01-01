# URL : https://m.stock.naver.com/ (WTI fallback: Yahoo Finance CL=F)

import pandas as pd

from core.cons import NAVER_ECONOMY_QUEUE as QUEUE
from core.tIO import download_with_retry, get_json, get_output_path, save_df_as_tsv

OUTPUT_PATH = get_output_path("KR/economy/D", "markets.tsv")
YAHOO_LOOKBACK_YEARS = 1


def get_raw_priceDF(url: str, keys: list[str] | None = None) -> pd.DataFrame:
    if keys is None:
        keys = ["result"]
    rstDF = pd.DataFrame.from_dict(get_json(url, keys))
    return rstDF


def get_priceDF(url: str, keys: list[str] | None = None) -> pd.DataFrame:
    rstDF = get_raw_priceDF(url, keys)
    return rstDF.set_index("localDate").loc[:, ["closePrice"]]


def get_yahoo_priceDF(ticker: str, years: int = YAHOO_LOOKBACK_YEARS) -> pd.DataFrame:
    start_date = (pd.Timestamp.today().normalize() - pd.DateOffset(years=years)).strftime(
        "%Y-%m-%d"
    )
    raw_df = download_with_retry(ticker, start_date, src="yahoo")
    price_col = "Close" if "Close" in raw_df.columns else "Adj Close"
    close_series = raw_df[price_col]
    if isinstance(close_series, pd.DataFrame):
        close_series = close_series.iloc[:, 0]

    rst_index = pd.to_datetime(raw_df.index).strftime("%Y%m%d")
    rst_df = pd.DataFrame({"closePrice": close_series.round(2).to_numpy()}, index=rst_index)
    rst_df = rst_df.loc[~rst_df.index.duplicated(keep="last")].copy()
    rst_df.index.name = "localDate"
    return rst_df


def fetch_indicator_df(elem: dict) -> pd.DataFrame:
    if elem.get("source") == "yahoo":
        return get_yahoo_priceDF(elem["ticker"])
    return get_priceDF(elem["url"], elem.get("keys", ["result"]))


def main():
    _data_lst = []

    print("Start Downloading Daily Market Indicators")
    for elem in QUEUE:
        _df = fetch_indicator_df(elem)
        _data_lst.append(_df)
        print(" - Downloaded:", elem["name"])

    print("Data Download is Complete")

    df_D = pd.concat(_data_lst, axis=1)
    df_D.columns = [elem["name"] for elem in QUEUE]
    df_D.index = pd.to_datetime(df_D.index, format="%Y%m%d")
    df_D.index.name = "localDate"
    df_D = df_D.sort_index().astype("float64")

    save_df_as_tsv(df_D, OUTPUT_PATH)
    print("Successfully completed daily market indicators update.")


if __name__ == "__main__":
    main()
