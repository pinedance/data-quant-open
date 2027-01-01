from __future__ import annotations

import datetime
import json
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader

from quant_data.analytics.dashboard import DashboardAnalyzer
from quant_data.analytics.metrics import (
    MOMENTUM_KEYS,
    calculate_daily_average_momentum,
    calculate_daily_momentums,
    calculate_macd,
)
from quant_data.config import (
    DatasetsConfig,
    PageConfig,
    ResolvedPaths,
    get_settings,
    resolve_dataset_path,
)
from quant_data.publishing.notifier import send_telegram_dashboard_summary
from quant_data.storage.dates import to_timestamp
from quant_data.storage.io import load_json, save_df_as_html_table, save_json
from quant_data.storage.tables import check_nans, post_process_price, resample_monthly

V2_EXTRA_CONTEXT: dict[str, str] = {
    "market_regime_href": "../us/market-regime.html",
    "us_dashboard_href": "overview.html",
}


def filter_dashboard_data(data: dict[str, Any] | None, region: str) -> dict[str, Any] | None:
    if not data:
        return None
    base_dates = data.get("base_dates", {})
    return {
        "base_date": base_dates.get(region, ""),
        "base_dates": base_dates,
        "market_regime": data["market_regime"],
        "trend_breakouts": {
            "up_breakouts": [
                e for e in data["trend_breakouts"]["up_breakouts"] if e["region"] == region
            ],
            "down_breakouts": [
                e for e in data["trend_breakouts"]["down_breakouts"] if e["region"] == region
            ],
        },
        "monthly_momentum": [e for e in data["monthly_momentum"] if e["region"] == region],
        "valuation_extremes": [e for e in data["valuation_extremes"] if e["region"] == region],
        "rsi_extremes": [e for e in data.get("rsi_extremes", []) if e["region"] == region],
        "macro_rotation": [e for e in data.get("macro_rotation", []) if e["region"] == region],
        "data_quality_status": [e for e in data["data_quality_status"] if e["region"] == region],
        "last_updated": data["last_updated"],
    }


def check_nans_for_dashboard(
    df: pd.DataFrame,
    region: str,
    names_dict: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    nan_info = check_nans(df)
    dashboard_nan_status: list[dict[str, Any]] = []
    for item in nan_info:
        col = str(item["column"])
        ticker = col[1:] if (region == "KR" and col.startswith("A")) else col
        name = names_dict.get(ticker, ticker) if names_dict else ticker
        dashboard_nan_status.append(
            {
                "column": col,
                "ticker": ticker,
                "name": name,
                "region": region,
                "count": item["count"],
                "range": f"{item['start']} ~ {item['end']}",
            }
        )
    return dashboard_nan_status


def _ensure_dir(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)


def convert_tsv_to_html(tsv_path: Path, html_path: Path) -> bool:
    try:
        df = pd.read_csv(tsv_path, sep="\t", index_col=0, header=0)
        save_df_as_html_table(df, html_path)
        return True
    except Exception as e:  # noqa: BLE001 - per-file conversion failure should not abort entire build
        print(f"⚠️  Error converting {tsv_path.name}: {e}")
        return False


def save_derived_df_to_html(df: pd.DataFrame, html_path: Path) -> bool:
    try:
        save_df_as_html_table(df, html_path)
        return True
    except Exception as e:  # noqa: BLE001 - per-file derived output failure should not abort entire build
        print(f"⚠️  Error saving derived {html_path.name}: {e}")
        return False


def _resolve_page_data_path(
    source_dir: Path,
    output_dir: Path,
    data_file: str,
    datasets: DatasetsConfig,
) -> Path | None:
    spec = datasets.find_by_path(data_file)
    if spec is not None:
        return resolve_dataset_path(source_dir, spec)
    source_candidate = source_dir / data_file
    if source_candidate.exists():
        return source_candidate
    output_candidate = output_dir / data_file
    if output_candidate.exists():
        return output_candidate
    return None


def render_page(
    env: Environment,
    page_config: PageConfig,
    source_dir: Path,
    output_dir: Path,
    datasets: DatasetsConfig,
    extra_context: dict[str, Any] | None = None,
    explicit_data_path: Path | None = None,
) -> None:
    data_path = (
        explicit_data_path
        if explicit_data_path is not None
        else _resolve_page_data_path(source_dir, output_dir, page_config.data_file, datasets)
    )
    if data_path is None or not data_path.exists():
        print(f"⚠️  데이터 파일이 없습니다: {page_config.data_file} (resolved: {data_path})")
        return

    full_data = load_json(data_path)
    data = full_data.get(page_config.data_key, []) if page_config.data_key else full_data

    context: dict[str, Any] = extra_context or {}
    if page_config.template in ("table", "dashboard", "market_regime"):
        template_name = (
            "pages/generic_table.html.j2"
            if page_config.template == "table"
            else f"pages/{page_config.template}.html.j2"
        )
        output_path = output_dir / f"{page_config.name}.html"
        page_template = env.get_template(template_name)
        columns = [{"key": c.key, "label": c.label} for c in page_config.columns]
        content = page_template.render(
            data=data, columns=columns, region=page_config.region, **context
        )
        layout_template = env.get_template("layouts/data.html")
        html = layout_template.render(content=content, title=page_config.title)

        _ensure_dir(output_path.parent)
        output_path.write_text(html, encoding="utf-8")
        print(f"✓ {output_path}")

    json_output_path = output_dir / f"{page_config.name}.json"
    page_template = env.get_template("pages/generic_json.j2")
    json_content = page_template.render(data=data)
    layout_template = env.get_template("layouts/json.html")
    json_output = layout_template.render(content=json_content, title=page_config.title)

    _ensure_dir(json_output_path.parent)
    json_output_path.write_text(json_output, encoding="utf-8")
    print(f"✓ {json_output_path}")


def compute_region_derived_tables(price_raw: pd.DataFrame, region: str) -> dict[str, pd.DataFrame]:
    analytics_cfg = get_settings().analytics
    price_ema_span = analytics_cfg.price_ema_span
    recent_days_count = analytics_cfg.recent_days_count
    reg = region.lower()

    sorted_raw = price_raw.sort_index().astype("float64")
    price_ema3 = pd.DataFrame(sorted_raw.ewm(span=price_ema_span).mean())

    price_raw_m_eom = resample_monthly(sorted_raw, method="eom")
    price_ema3_m_eom = resample_monthly(price_ema3, method="eom")
    price_raw_m_curr = resample_monthly(sorted_raw, method="current")
    price_ema3_m_curr = resample_monthly(price_ema3, method="current")

    macd_line_raw_curr, macd_hist_raw_curr = calculate_macd(price_raw_m_curr)
    macd_line_ema3_curr, macd_hist_ema3_curr = calculate_macd(price_ema3_m_curr)
    macd_line_raw_eom, macd_hist_raw_eom = calculate_macd(price_raw_m_eom)
    macd_line_ema3_eom, macd_hist_ema3_eom = calculate_macd(price_ema3_m_eom)

    moms_d_raw = calculate_daily_momentums(sorted_raw)
    moms_d_ema3 = calculate_daily_momentums(price_ema3)

    raw_proc = post_process_price(sorted_raw)
    ema3_proc = post_process_price(price_ema3)

    tables: dict[str, pd.DataFrame] = {
        f"equities/{reg}/price/daily/ema3.html": ema3_proc,
        f"equities/{reg}/price/daily/close-300.html": raw_proc.tail(recent_days_count),
        f"equities/{reg}/price/daily/ema3-300.html": ema3_proc.tail(recent_days_count),
        f"equities/{reg}/price/monthly/close-eom.html": post_process_price(price_raw_m_eom),
        f"equities/{reg}/price/monthly/ema3-eom.html": post_process_price(price_ema3_m_eom),
        f"equities/{reg}/price/monthly/close-current.html": post_process_price(price_raw_m_curr),
        f"equities/{reg}/price/monthly/ema3-current.html": post_process_price(price_ema3_m_curr),
        f"equities/{reg}/signals/macd/monthly/close-current-line.html": post_process_price(
            macd_line_raw_curr
        ),
        f"equities/{reg}/signals/macd/monthly/close-current-histogram.html": post_process_price(
            macd_hist_raw_curr
        ),
        f"equities/{reg}/signals/macd/monthly/ema3-current-line.html": post_process_price(
            macd_line_ema3_curr
        ),
        f"equities/{reg}/signals/macd/monthly/ema3-current-histogram.html": post_process_price(
            macd_hist_ema3_curr
        ),
        f"equities/{reg}/signals/macd/monthly/close-eom-line.html": post_process_price(
            macd_line_raw_eom
        ),
        f"equities/{reg}/signals/macd/monthly/close-eom-histogram.html": post_process_price(
            macd_hist_raw_eom
        ),
        f"equities/{reg}/signals/macd/monthly/ema3-eom-line.html": post_process_price(
            macd_line_ema3_eom
        ),
        f"equities/{reg}/signals/macd/monthly/ema3-eom-histogram.html": post_process_price(
            macd_hist_ema3_eom
        ),
    }
    for key in MOMENTUM_KEYS:
        raw_mom = moms_d_raw[key]
        ema3_mom = moms_d_ema3[key]
        assert isinstance(raw_mom, pd.DataFrame) and isinstance(ema3_mom, pd.DataFrame)
        k_lower = key.lower()
        tables[f"equities/{reg}/signals/momentum/{k_lower}/daily/close.html"] = post_process_price(
            raw_mom
        )
        tables[f"equities/{reg}/signals/momentum/{k_lower}/daily/ema3.html"] = post_process_price(
            ema3_mom
        )

    return tables


def process_v2_tables(
    paths: ResolvedPaths, datasets: DatasetsConfig | None = None
) -> tuple[int, int]:
    source_dir = paths.source
    output_dir = paths.v2
    if not source_dir.exists():
        print(f"⚠️  Source directory not found: {source_dir}")
        return 0, 0

    ds = datasets if datasets is not None else get_settings().datasets
    tsv_tasks: list[tuple[str, Path, Path]] = []
    for name, spec in ds.tsv_datasets():
        tsv_path = resolve_dataset_path(source_dir, spec)
        if tsv_path is None:
            print(f"ℹ️  Skipping absent optional dataset '{name}' ({spec.path})")
            continue
        html_path = output_dir / Path(spec.path).with_suffix(".html")
        tsv_tasks.append((spec.path, tsv_path, html_path))

    derived_tasks: list[tuple[str, pd.DataFrame, Path]] = []
    for region, price_spec in (("US", ds.us_daily_prices), ("KR", ds.kr_daily_prices)):
        raw_path = resolve_dataset_path(source_dir, price_spec)
        if raw_path is not None:
            df_raw = pd.read_csv(
                raw_path, sep="\t", index_col=0, header=0, parse_dates=True
            ).sort_index()
            for rel_html, df_derived in compute_region_derived_tables(df_raw, region).items():
                derived_tasks.append((rel_html, df_derived, output_dir / rel_html))

    converted_count = 0
    failed_count = 0
    max_workers = os.cpu_count() or 4
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures: dict[Any, tuple[str, Path]] = {}
        for label, tsv, html in tsv_tasks:
            futures[executor.submit(convert_tsv_to_html, tsv, html)] = (label, html)
        for rel_html, df_derived, html in derived_tasks:
            futures[executor.submit(save_derived_df_to_html, df_derived, html)] = (rel_html, html)

        for future, (label, html_path) in futures.items():
            try:
                if future.result():
                    converted_count += 1
                    print(f"✓ Generated {label} → {html_path.name}")
                else:
                    failed_count += 1
            except Exception as e:  # noqa: BLE001 - report worker failure and continue remaining outputs
                print(f"❌ Error generating {label}: {e}")
                failed_count += 1

    print(f"   Total v2 tables: {converted_count} generated, {failed_count} failed")
    return converted_count, failed_count


def load_and_clean_dataset(
    paths: ResolvedPaths,
    datasets: DatasetsConfig | None = None,
) -> tuple[
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
]:
    ds = datasets if datasets is not None else get_settings().datasets
    min_required_days = get_settings().analytics.ma_long_window

    us_path = resolve_dataset_path(paths.source, ds.us_daily_prices)
    if us_path is None:
        raise FileNotFoundError(
            f"US daily prices dataset not found under {paths.source} "
            f"(expected {ds.us_daily_prices.path})"
        )
    kr_path = resolve_dataset_path(paths.source, ds.kr_daily_prices)
    if kr_path is None:
        raise FileNotFoundError(
            f"KR daily prices dataset not found under {paths.source} "
            f"(expected {ds.kr_daily_prices.path})"
        )

    df_us_raw_dt = pd.read_csv(
        us_path,
        sep="\t",
        index_col=0,
        header=0,
        parse_dates=True,
    ).sort_index()
    df_kr_raw_dt = pd.read_csv(
        kr_path,
        sep="\t",
        index_col=0,
        header=0,
        parse_dates=True,
    ).sort_index()

    if len(df_us_raw_dt) < min_required_days or len(df_kr_raw_dt) < min_required_days:
        raise ValueError(
            f"Total price history is shorter than required window ({min_required_days} days)."
        )

    us_m_eom_dt = resample_monthly(df_us_raw_dt, method="eom")
    _, us_hist_eom_dt = calculate_macd(us_m_eom_dt)
    kr_m_eom_dt = resample_monthly(df_kr_raw_dt, method="eom")
    _, kr_hist_eom_dt = calculate_macd(kr_m_eom_dt)

    df_us_d = post_process_price(df_us_raw_dt)
    df_us_m = post_process_price(us_m_eom_dt)
    df_us_hist = post_process_price(us_hist_eom_dt)

    df_kr_d = post_process_price(df_kr_raw_dt)
    df_kr_m = post_process_price(kr_m_eom_dt)
    df_kr_hist = post_process_price(kr_hist_eom_dt)

    df_us_d_raw = df_us_d.copy()
    df_kr_d_raw = df_kr_d.copy()

    valid_us_counts = df_us_d.notna().sum()
    clean_us_cols = valid_us_counts[valid_us_counts >= min_required_days].index
    us_excluded = df_us_d.columns.difference(clean_us_cols)
    if not us_excluded.empty:
        print(
            f"⚠️  Excluding US tickers (insufficient history < {min_required_days} days): "
            f"{list(us_excluded)}"
        )
    df_us_d = pd.DataFrame(df_us_d.loc[:, clean_us_cols].ffill().bfill())
    df_us_m = pd.DataFrame(df_us_m.loc[:, clean_us_cols].ffill().bfill())
    df_us_hist = pd.DataFrame(df_us_hist.loc[:, clean_us_cols].ffill().bfill())

    valid_kr_counts = df_kr_d.notna().sum()
    clean_kr_cols = valid_kr_counts[valid_kr_counts >= min_required_days].index
    kr_excluded = df_kr_d.columns.difference(clean_kr_cols)
    if not kr_excluded.empty:
        clean_names = [str(c).removeprefix("A") for c in kr_excluded]
        print(
            f"⚠️  Excluding KR tickers (insufficient history < {min_required_days} days): "
            f"{clean_names}"
        )
    df_kr_d = pd.DataFrame(df_kr_d.loc[:, clean_kr_cols].ffill().bfill())
    df_kr_m = pd.DataFrame(df_kr_m.loc[:, clean_kr_cols].ffill().bfill())
    df_kr_hist = pd.DataFrame(df_kr_hist.loc[:, clean_kr_cols].ffill().bfill())

    return (
        df_us_d,
        df_us_m,
        df_us_hist,
        df_kr_d,
        df_kr_m,
        df_kr_hist,
        df_us_d_raw,
        df_kr_d_raw,
    )


def _format_momentum_series(mom_series: pd.Series) -> dict[str, Any]:
    valid_series = mom_series.dropna()
    if valid_series.empty:
        return {"tip_momentum": 0.0, "status": "Bearish", "series": []}

    pct_series = (valid_series * 100.0).round(2)
    last_val = float(pct_series.iloc[-1])
    dates = pd.DatetimeIndex(valid_series.index).strftime("%Y-%m-%d").tolist()
    values = pct_series.tolist()

    return {
        "tip_momentum": last_val,
        "status": "Bullish" if last_val > 0 else "Bearish",
        "series": [{"date": d, "momentum": v} for d, v in zip(dates, values, strict=True)],
    }


def _serialize_momentum_series(prices_df: pd.DataFrame, ticker: str = "TIP") -> dict[str, Any]:
    if ticker not in prices_df.columns:
        return {"tip_momentum": 0.0, "status": "Bearish", "series": []}

    mom_df = calculate_daily_average_momentum(prices_df.loc[:, [ticker]])
    assert isinstance(mom_df, pd.DataFrame)
    return _format_momentum_series(pd.Series(mom_df[ticker]))


def build_market_regime_data(
    paths: ResolvedPaths,
    datasets: DatasetsConfig | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    ds = datasets if datasets is not None else settings.datasets
    price_ema_span = settings.analytics.price_ema_span
    price_path = resolve_dataset_path(paths.source, ds.us_daily_prices)
    if price_path is None:
        raise FileNotFoundError(
            f"US daily prices dataset not found under {paths.source} "
            f"(expected {ds.us_daily_prices.path})"
        )
    df_raw = pd.read_csv(price_path, sep="\t", index_col=0, header=0, parse_dates=True).sort_index()
    df_ema3 = pd.DataFrame(df_raw.ewm(span=price_ema_span).mean())
    base_date = to_timestamp(df_raw.index[-1]).strftime("%Y-%m-%d") if not df_raw.empty else ""

    payload: dict[str, Any] = {
        "base_date": base_date,
        "ticker": "TIP",
        "raw": _serialize_momentum_series(df_raw, "TIP"),
        "ema3": _serialize_momentum_series(df_ema3, "TIP"),
        "last_updated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    out_path = paths.v2 / "dashboards" / "us" / "market-regime.json"
    save_json(payload, out_path, indent=2)
    print(f"✓ Saved US market regime data -> {out_path}")
    return payload


def build_site(no_message: bool = False) -> None:
    from quant_data.publishing.legacy import publish_legacy_surface

    print("🔨 Building site with Jinja2...")
    settings = get_settings()
    paths = settings.paths.resolve(settings.base_dir)
    pages = settings.pages

    if not pages:
        print("⚠️  설정된 페이지가 없습니다")
        return

    print(f"   Found {len(pages)} v2 page(s) to generate")
    print(f"   Templates: {paths.templates}")
    print(f"   Source: {paths.source}")
    print(f"   Output (v2): {paths.v2}")
    print(f"   Output (legacy dist): {paths.legacy}")

    if paths.output.exists():
        shutil.rmtree(paths.output)
    _ensure_dir(paths.output)

    print("\n📊 Running Quant Dashboard analysis...")
    (
        df_us_d,
        df_us_m,
        df_us_hist,
        df_kr_d,
        df_kr_m,
        df_kr_hist,
        df_us_d_raw,
        df_kr_d_raw,
    ) = load_and_clean_dataset(paths, settings.datasets)

    analyzer = DashboardAnalyzer(
        names_dict={},
        df_us_d=df_us_d,
        df_us_m=df_us_m,
        df_us_hist=df_us_hist,
        df_kr_d=df_kr_d,
        df_kr_m=df_kr_m,
        df_kr_hist=df_kr_hist,
    )

    try:
        dashboard_data = analyzer.analyze()
        nan_status: list[dict[str, Any]] = []
        nan_status.extend(check_nans_for_dashboard(df_us_d_raw, "US", analyzer.names_dict))
        nan_status.extend(check_nans_for_dashboard(df_kr_d_raw, "KR", analyzer.names_dict))
        dashboard_data["data_quality_status"] = nan_status

        for region in ("US", "KR"):
            filtered_data = filter_dashboard_data(dashboard_data, region)
            json_output_path = paths.v2 / "dashboards" / region.lower() / "overview.json"
            save_json(filtered_data, json_output_path, indent=2)
            print(f"✓ Saved {region} dashboard data -> {json_output_path}")
    except Exception as e:  # noqa: BLE001 - continue building static pages even if dashboard fails
        print(f"❌ Error during dashboard analysis: {e}")
        dashboard_data = None

    try:
        build_market_regime_data(paths, settings.datasets)
    except Exception as e:  # noqa: BLE001 - continue building static pages if regime JSON fails
        print(f"❌ Error building market regime data: {e}")

    env = Environment(loader=FileSystemLoader(paths.templates), autoescape=False)
    env.filters["tojson"] = lambda value: json.dumps(
        value, ensure_ascii=False, indent=None, separators=(",", ": ")
    )

    print("\n📄 Rendering v2 pages from config...")
    for page_config in pages:
        try:
            render_page(
                env,
                page_config,
                source_dir=paths.source,
                output_dir=paths.v2,
                datasets=settings.datasets,
                extra_context=V2_EXTRA_CONTEXT,
            )
        except Exception as e:  # noqa: BLE001 - continue rendering remaining pages
            print(f"❌ Error rendering {page_config.name}: {e}")

    print(f"\n📋 Building v2 tables from declared datasets in {paths.source}...")
    process_v2_tables(paths, settings.datasets)

    print(f"\n🕰️  Publishing frozen legacy compatibility surface -> {paths.legacy}...")
    publish_legacy_surface(env, paths, settings)

    if dashboard_data and not no_message:
        try:
            print("\n📬 Sending Telegram dashboard summary...")
            send_telegram_dashboard_summary(dashboard_data)
            print("✓ Telegram dashboard summary sent.")
        except Exception as e:  # noqa: BLE001 - notification failure should not fail build artifact
            print(f"❌ Failed to send Telegram dashboard summary: {e}")

    print("\n✅ Build completed!")
    print(f"   Output: {paths.output}")
