import pandas as pd

from quant_data.storage.tables import resample_monthly


def test_resample_monthly_eom_appends_current_exact_date():
    idx = pd.to_datetime(["2026-05-29", "2026-06-01", "2026-06-02", "2026-06-05"])
    df = pd.DataFrame({"A": [10.0, 11.0, 12.0, 13.0]}, index=idx)

    res = resample_monthly(df, method="eom")

    assert len(res) == 2
    assert res.index[0] == pd.Timestamp("2026-05-31")
    assert res.index[1] == pd.Timestamp("2026-06-05")
