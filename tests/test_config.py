import pytest

from quant_data.config import DatasetSpec, get_settings, load_settings, resolve_dataset_path

_MINIMAL_DATASETS_YAML = """
datasets:
  kr_listings: {path: listings/kr/securities.json, legacy_source: KR/data/stocklist.json}
  us_listings: {path: listings/us/etf.json, legacy_source: US/data/stocklist.json}
  trading_days: {path: stats/market/trading-days.json, legacy_source: data/misc.json}
  kr_daily_prices: {path: equities/kr/price/daily/close.tsv, legacy_source: KR/stocks/price/D/raw.tsv}
  kr_daily_recent_prices: {path: equities/kr/price/daily/recent.tsv, legacy_source: KR/stocks/price/D/raw-nv.tsv}
  us_daily_prices: {path: equities/us/price/daily/close.tsv, legacy_source: US/stocks/price/D/raw.tsv}
  global_daily_markets: {path: macro/global/markets/daily/close.tsv, legacy_source: KR/economy/D/markets.tsv}
  kr_daily_rates: {path: macro/kr/rates/daily/yields.tsv, legacy_source: KR/economy/D/ECOS.tsv}
  kr_monthly_macro: {path: macro/kr/indicators/monthly/core.tsv, legacy_source: KR/economy/M/ECOS.tsv}
  kr_quarterly_macro: {path: macro/kr/indicators/quarterly/core.tsv, legacy_source: KR/economy/Q/ECOS.tsv}
  kr_monthly_exports: {path: macro/kr/exports/monthly/daily-avg.tsv, legacy_source: KR/economy/M/average-daily-exports.tsv}
  us_daily_fx: {path: macro/us/fx/daily/rates.tsv, legacy_source: US/economy/D/data.tsv}
"""


def test_load_real_config_yaml():
    settings = get_settings()
    assert settings.paths.output == "_public"
    assert settings.paths.v2_subdir == "v2"
    assert settings.paths.legacy_subdir == "dist"
    assert len(settings.datasets.all_datasets()) == 12
    assert len(settings.datasets.tsv_datasets()) == 9
    assert len(settings.pages) == 6
    assert len(settings.sources.daily_markets) == 9
    assert len(settings.sources.kr_daily_rates) == 7
    assert len(settings.sources.kr_monthly_macro) == 25

    wti = next(item for item in settings.sources.daily_markets if item.name == "원유|WTI")
    assert wti.provider == "yahoo"
    assert wti.ticker == "CL=F"

    q_items = [item for item in settings.sources.kr_monthly_macro if item.cycle == "Q"]
    assert {item.name for item in q_items} == {"GDP|명목", "GNI|명목"}


def test_resolve_dataset_path_canonical_and_fallback(tmp_path):
    spec = DatasetSpec(
        path="equities/kr/price/daily/close.tsv",
        legacy_source="KR/stocks/price/D/raw.tsv",
    )
    assert resolve_dataset_path(tmp_path, spec) is None

    legacy_file = tmp_path / "KR/stocks/price/D/raw.tsv"
    legacy_file.parent.mkdir(parents=True)
    legacy_file.write_text("legacy", encoding="utf-8")
    assert resolve_dataset_path(tmp_path, spec) == legacy_file

    canonical_file = tmp_path / "equities/kr/price/daily/close.tsv"
    canonical_file.parent.mkdir(parents=True)
    canonical_file.write_text("canonical", encoding="utf-8")
    assert resolve_dataset_path(tmp_path, spec) == canonical_file


def test_load_settings_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "missing.yaml")


def test_load_settings_invalid_provider_raises(tmp_path):
    bad_cfg = tmp_path / "config.yaml"
    bad_cfg.write_text(
        f"""
paths:
  templates: templates
  source: output
  output: _public
  v2_subdir: v2
  legacy_subdir: dist
{_MINIMAL_DATASETS_YAML}
pages: []
site:
  base_url: "https://example.com"
  fallback_urls:
    kr_daily_prices: "https://example.com/kr.html"
    us_daily_prices: "https://example.com/us.html"
analytics:
  price_ema_span: 3
  recent_days_count: 300
  ma_short_window: 5
  ma_long_window: 200
  rsi_period: 14
  rsi_signal_period: 9
  sigma_threshold: 2.5
collection:
  price_history_months: 61
  max_worker_threads: 20
  min_data_points: 30
  success_rate_warning_threshold: 0.5
  trading_days_history_years: 5
  weeks_per_year: 52
  msg_separator_width: 20
  kr_rates_lookback_days: 400
  kr_rates_forward_days: 5
  kr_macro_start_month: "200301"
  kr_macro_forward_days: 30
sources:
  ticker_sheets:
    kr_prices: {{sheet_id: "a", sheet_name: "b"}}
    us_prices: {{sheet_id: "a", sheet_name: "b"}}
    us_daily_fx: {{sheet_id: "a", sheet_name: "b"}}
    kr_monthly_exports: {{sheet_id: "a", sheet_name: "b"}}
  daily_markets:
    - name: "bad"
      provider: "unknown"
  kr_daily_rates: []
  kr_monthly_macro: []
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid provider"):
        load_settings(bad_cfg)


def test_load_settings_missing_yahoo_ticker_raises(tmp_path):
    bad_cfg = tmp_path / "config.yaml"
    bad_cfg.write_text(
        f"""
paths:
  templates: templates
  source: output
  output: _public
  v2_subdir: v2
  legacy_subdir: dist
{_MINIMAL_DATASETS_YAML}
pages: []
site:
  base_url: "https://example.com"
  fallback_urls:
    kr_daily_prices: "https://example.com/kr.html"
    us_daily_prices: "https://example.com/us.html"
analytics:
  price_ema_span: 3
  recent_days_count: 300
  ma_short_window: 5
  ma_long_window: 200
  rsi_period: 14
  rsi_signal_period: 9
  sigma_threshold: 2.5
collection:
  price_history_months: 61
  max_worker_threads: 20
  min_data_points: 30
  success_rate_warning_threshold: 0.5
  trading_days_history_years: 5
  weeks_per_year: 52
  msg_separator_width: 20
  kr_rates_lookback_days: 400
  kr_rates_forward_days: 5
  kr_macro_start_month: "200301"
  kr_macro_forward_days: 30
sources:
  ticker_sheets:
    kr_prices: {{sheet_id: "a", sheet_name: "b"}}
    us_prices: {{sheet_id: "a", sheet_name: "b"}}
    us_daily_fx: {{sheet_id: "a", sheet_name: "b"}}
    kr_monthly_exports: {{sheet_id: "a", sheet_name: "b"}}
  daily_markets:
    - name: "wti"
      provider: "yahoo"
  kr_daily_rates: []
  kr_monthly_macro: []
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ticker"):
        load_settings(bad_cfg)


def test_load_settings_rejects_parent_traversal_dataset_path(tmp_path):
    bad_cfg = tmp_path / "config.yaml"
    bad_datasets = _MINIMAL_DATASETS_YAML.replace("listings/kr/securities.json", "../escape.json")
    bad_cfg.write_text(
        f"""
paths:
  templates: templates
  source: output
  output: _public
  v2_subdir: v2
  legacy_subdir: dist
{bad_datasets}
pages: []
site:
  base_url: "https://example.com"
  fallback_urls:
    kr_daily_prices: "https://example.com/kr.html"
    us_daily_prices: "https://example.com/us.html"
analytics:
  price_ema_span: 3
  recent_days_count: 300
  ma_short_window: 5
  ma_long_window: 200
  rsi_period: 14
  rsi_signal_period: 9
  sigma_threshold: 2.5
collection:
  price_history_months: 61
  max_worker_threads: 20
  min_data_points: 30
  success_rate_warning_threshold: 0.5
  trading_days_history_years: 5
  weeks_per_year: 52
  msg_separator_width: 20
  kr_rates_lookback_days: 400
  kr_rates_forward_days: 5
  kr_macro_start_month: "200301"
  kr_macro_forward_days: 30
sources:
  ticker_sheets:
    kr_prices: {{sheet_id: "a", sheet_name: "b"}}
    us_prices: {{sheet_id: "a", sheet_name: "b"}}
    us_daily_fx: {{sheet_id: "a", sheet_name: "b"}}
    kr_monthly_exports: {{sheet_id: "a", sheet_name: "b"}}
  daily_markets: []
  kr_daily_rates: []
  kr_monthly_macro: []
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="relative without"):
        load_settings(bad_cfg)
