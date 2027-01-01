import json
from dataclasses import replace

import numpy as np
import pandas as pd
from jinja2 import Environment, FileSystemLoader

from quant_data.analytics.dashboard import DashboardAnalyzer
from quant_data.config import ResolvedPaths, get_settings
from quant_data.publishing.legacy import (
    LEGACY_RAW_TABLE_MAP,
    legacy_derived_table_map,
    publish_legacy_surface,
)
from quant_data.publishing.site_builder import (
    V2_EXTRA_CONTEXT,
    compute_region_derived_tables,
    process_v2_tables,
    render_page,
)


def _make_paths(tmp_path):
    settings = get_settings()
    return ResolvedPaths(
        templates=settings.base_dir / settings.paths.templates,
        source=tmp_path / "source",
        output=tmp_path / "_public",
        v2_subdir="v2",
        legacy_subdir="dist",
    )


def test_legacy_derived_map_covers_all_computed_tables():
    dates = pd.date_range("2024-01-01", "2025-06-30", freq="D")
    df_raw = pd.DataFrame({"TIP": np.linspace(100.0, 110.0, len(dates))}, index=dates)

    for region in ("US", "KR"):
        computed_keys = set(compute_region_derived_tables(df_raw, region).keys())
        mapped_src = {src for src, _dst in legacy_derived_table_map(region)}
        assert computed_keys == mapped_src


def test_legacy_raw_map_covers_all_tsv_datasets():
    settings = get_settings()
    declared_html = {
        spec.path.removesuffix(".tsv") + ".html" for _name, spec in settings.datasets.tsv_datasets()
    }
    mapped_src = {src for src, _dst in LEGACY_RAW_TABLE_MAP}
    assert declared_html == mapped_src


def test_process_v2_tables_ignores_stray_tsv(tmp_path):
    paths = _make_paths(tmp_path)
    paths.source.mkdir(parents=True)

    # One declared canonical dataset + one stray/legacy TSV outside declared datasets
    declared = paths.source / "macro/global/markets/daily/close.tsv"
    declared.parent.mkdir(parents=True)
    pd.DataFrame({"S&P500": [5000.0, 5010.0]}, index=pd.Index(["2026-12-01", "2026-12-02"])).to_csv(
        declared, sep="\t"
    )
    stray = paths.source / "stray/rogue.tsv"
    stray.parent.mkdir(parents=True)
    pd.DataFrame({"X": [1.0]}, index=pd.Index(["2026-12-01"])).to_csv(stray, sep="\t")

    converted, failed = process_v2_tables(paths, get_settings().datasets)
    assert failed == 0
    assert converted == 1
    assert (paths.v2 / "macro/global/markets/daily/close.html").exists()
    assert not (paths.v2 / "stray/rogue.html").exists()


def test_publish_legacy_surface_separates_v2_and_dist_with_valid_hrefs(tmp_path):
    settings = get_settings()
    paths = _make_paths(tmp_path)

    # Seed minimal canonical listing & stats files
    kr_list = paths.source / "listings/kr/securities.json"
    kr_list.parent.mkdir(parents=True)
    kr_list.write_text(
        json.dumps({"Co": [{"cd": "A069500", "nm": "KODEX 200", "gb": "ETF"}]}), encoding="utf-8"
    )
    stats_file = paths.source / "stats/market/trading-days.json"
    stats_file.parent.mkdir(parents=True)
    stats_file.write_text(
        json.dumps([{"key": "days_per_week_in_US", "value": 4.8}]), encoding="utf-8"
    )

    # Seed minimal dashboard & regime JSON under _public/v2/
    dash_payload = {
        "base_date": "2026-12-30",
        "base_dates": {"US": "2026-12-30", "KR": "2026-12-30"},
        "market_regime": {"tip_momentum": 1.5, "status": "Bullish"},
        "trend_breakouts": {"up_breakouts": [], "down_breakouts": []},
        "monthly_momentum": [],
        "valuation_extremes": [],
        "rsi_extremes": [],
        "macro_rotation": [],
        "data_quality_status": [],
        "last_updated": "2026-12-30 12:00:00",
    }
    for region in ("us", "kr"):
        p = paths.v2 / f"dashboards/{region}/overview.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dash_payload), encoding="utf-8")

    regime_payload = {
        "base_date": "2026-12-30",
        "ticker": "TIP",
        "raw": {"tip_momentum": 1.2, "status": "Bullish", "series": []},
        "ema3": {"tip_momentum": 1.3, "status": "Bullish", "series": []},
        "last_updated": "2026-12-30 12:00:00",
    }
    regime_path = paths.v2 / "dashboards/us/market-regime.json"
    regime_path.parent.mkdir(parents=True, exist_ok=True)
    regime_path.write_text(json.dumps(regime_payload), encoding="utf-8")

    # Seed one v2 HTML table
    table_src = paths.v2 / "macro/global/markets/daily/close.html"
    table_src.parent.mkdir(parents=True, exist_ok=True)
    table_src.write_text("<table><tr><td>42</td></tr></table>", encoding="utf-8")

    env = Environment(loader=FileSystemLoader(paths.templates), autoescape=False)
    env.filters["tojson"] = lambda value: json.dumps(value, ensure_ascii=False)

    for page_cfg in settings.pages:
        render_page(
            env,
            page_cfg,
            source_dir=paths.source,
            output_dir=paths.v2,
            datasets=settings.datasets,
            extra_context=V2_EXTRA_CONTEXT,
        )

    copied, _skipped = publish_legacy_surface(env, paths, settings)
    assert copied == 1

    # Verify byte-identical table copy
    assert (paths.legacy / "KR/economy/D/markets.html").read_bytes() == table_src.read_bytes()

    # Verify v2 links stay inside v2
    v2_dash_html = (paths.v2 / "dashboards/us/overview.html").read_text(encoding="utf-8")
    v2_regime_html = (paths.v2 / "dashboards/us/market-regime.html").read_text(encoding="utf-8")
    assert "../us/market-regime.html" in v2_dash_html
    assert "../US/market-regime.html" not in v2_dash_html
    assert 'href="overview.html"' in v2_regime_html

    # Verify legacy dist links stay inside dist
    dist_dash_html = (paths.legacy / "US/dashboard.html").read_text(encoding="utf-8")
    dist_regime_html = (paths.legacy / "US/market-regime.html").read_text(encoding="utf-8")
    assert "../US/market-regime.html" in dist_dash_html
    assert 'href="dashboard.html"' in dist_regime_html

    # Verify isolation: no legacy names in v2, no v2-only us/etf in dist
    assert not (paths.v2 / "CompanyList.html").exists()
    assert not (paths.legacy / "listings/us/etf.html").exists()


def test_dashboard_analyzer_loads_names_from_canonical_listings(tmp_path, monkeypatch):
    real = get_settings()
    custom_paths = replace(real.paths, source=str(tmp_path))
    custom_settings = replace(real, base_dir=tmp_path, paths=custom_paths)
    monkeypatch.setattr("quant_data.analytics.dashboard.get_settings", lambda: custom_settings)

    # Legacy paths alone are ignored after canonical migration
    kr_legacy = tmp_path / "KR/data/stocklist.json"
    kr_legacy.parent.mkdir(parents=True)
    kr_legacy.write_text(
        json.dumps({"Co": [{"cd": "A069500", "nm": "Legacy KR"}]}), encoding="utf-8"
    )
    empty = pd.DataFrame()
    analyzer_legacy_only = DashboardAnalyzer({}, empty, empty, empty, empty, empty, empty)
    assert analyzer_legacy_only.names_dict == {}

    # Canonical listings are loaded cleanly
    kr_canon = tmp_path / "listings/kr/securities.json"
    kr_canon.parent.mkdir(parents=True)
    kr_canon.write_text(
        json.dumps({"Co": [{"cd": "A069500", "nm": "Canonical KR"}]}), encoding="utf-8"
    )
    us_canon = tmp_path / "listings/us/etf.json"
    us_canon.parent.mkdir(parents=True)
    us_canon.write_text(json.dumps({"Co": [{"cd": "SPY", "nm": "Canonical US"}]}), encoding="utf-8")
    analyzer_canon = DashboardAnalyzer({}, empty, empty, empty, empty, empty, empty)
    assert analyzer_canon.names_dict == {"069500": "Canonical KR", "SPY": "Canonical US"}
