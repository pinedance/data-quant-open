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
from quant_data.config import PageConfig, ResolvedPaths, get_settings
from quant_data.publishing.notifier import send_telegram_dashboard_summary
from quant_data.storage.dates import to_timestamp
from quant_data.storage.io import load_json, save_df_as_html_table, save_json
from quant_data.storage.tables import check_nans, post_process_price, resample_monthly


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


def render_page(env: Environment, page_config: PageConfig, paths: ResolvedPaths) -> None:
    data_path = paths.data / page_config.data_file
    if not data_path.exists():
        fallback_path = paths.dist / page_config.data_file
        if fallback_path.exists():
            data_path = fallback_path
        else:
            print(f"⚠️  데이터 파일이 없습니다: {data_path} (또는 {fallback_path})")
            return

    full_data = load_json(data_path)
    data = full_data.get(page_config.data_key, []) if page_config.data_key else full_data

    if page_config.template in ("table", "dashboard", "market_regime"):
        template_name = (
            "pages/generic_table.html.j2"
            if page_config.template == "table"
            else f"pages/{page_config.template}.html.j2"
        )
        output_path = paths.dist / f"{page_config.name}.html"
        page_template = env.get_template(template_name)
        columns = [{"key": c.key, "label": c.label} for c in page_config.columns]
        content = page_template.render(data=data, columns=columns, region=page_config.region)
        layout_template = env.get_template("layouts/data.html")
        html = layout_template.render(content=content, title=page_config.title)

        _ensure_dir(output_path.parent)
        output_path.write_text(html, encoding="utf-8")
        print(f"✓ {output_path}")

    json_output_path = paths.dist / f"{page_config.name}.json"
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
        f"{region}/stocks/price/D/ema3.html": ema3_proc,
        f"{region}/stocks/price/D/raw-300.html": raw_proc.tail(recent_days_count),
        f"{region}/stocks/price/D/ema3-300.html": ema3_proc.tail(recent_days_count),
        f"{region}/stocks/price/M/raw-eom.html": post_process_price(price_raw_m_eom),
        f"{region}/stocks/price/M/ema3-eom.html": post_process_price(price_ema3_m_eom),
        f"{region}/stocks/price/M/raw-current.html": post_process_price(price_raw_m_curr),
        f"{region}/stocks/price/M/ema3-current.html": post_process_price(price_ema3_m_curr),
        f"{region}/stocks/signals/MACD/M/raw-current-line.html": post_process_price(
            macd_line_raw_curr
        ),
        f"{region}/stocks/signals/MACD/M/raw-current-histogram.html": post_process_price(
            macd_hist_raw_curr
        ),
        f"{region}/stocks/signals/MACD/M/ema3-current-line.html": post_process_price(
            macd_line_ema3_curr
        ),
        f"{region}/stocks/signals/MACD/M/ema3-current-histogram.html": post_process_price(
            macd_hist_ema3_curr
        ),
        f"{region}/stocks/signals/MACD/M/raw-eom-line.html": post_process_price(macd_line_raw_eom),
        f"{region}/stocks/signals/MACD/M/raw-eom-histogram.html": post_process_price(
            macd_hist_raw_eom
        ),
        f"{region}/stocks/signals/MACD/M/ema3-eom-line.html": post_process_price(
            macd_line_ema3_eom
        ),
        f"{region}/stocks/signals/MACD/M/ema3-eom-histogram.html": post_process_price(
            macd_hist_ema3_eom
        ),
    }
    for key in MOMENTUM_KEYS:
        raw_mom = moms_d_raw[key]
        ema3_mom = moms_d_ema3[key]
        assert isinstance(raw_mom, pd.DataFrame) and isinstance(ema3_mom, pd.DataFrame)
        tables[f"{region}/stocks/signals/momentum/{key}/D/raw.html"] = post_process_price(raw_mom)
        tables[f"{region}/stocks/signals/momentum/{key}/D/ema3.html"] = post_process_price(ema3_mom)

    return tables


def process_dist_files(paths: ResolvedPaths) -> None:
    source_dir = paths.source
    output_dir = paths.dist
    if not source_dir.exists():
        print(f"⚠️  Source directory not found: {source_dir}")
        return

    tsv_tasks: list[tuple[Path, Path]] = []
    for tsv_file in source_dir.rglob("*.tsv"):
        relative_path = tsv_file.relative_to(source_dir)
        html_path = output_dir / relative_path.with_suffix(".html")
        tsv_tasks.append((tsv_file, html_path))

    derived_tasks: list[tuple[str, pd.DataFrame, Path]] = []
    for region in ("US", "KR"):
        raw_path = source_dir / f"{region}/stocks/price/D/raw.tsv"
        if raw_path.exists():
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
        for tsv, html in tsv_tasks:
            futures[executor.submit(convert_tsv_to_html, tsv, html)] = (
                str(tsv.relative_to(source_dir)),
                html,
            )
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

    print(f"   Total: {converted_count} generated, {failed_count} failed")


def load_and_clean_dataset(
    paths: ResolvedPaths,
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
    min_required_days = get_settings().analytics.ma_long_window

    df_us_raw_dt = pd.read_csv(
        paths.source / "US/stocks/price/D/raw.tsv",
        sep="\t",
        index_col=0,
        header=0,
        parse_dates=True,
    ).sort_index()
    df_kr_raw_dt = pd.read_csv(
        paths.source / "KR/stocks/price/D/raw.tsv",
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


def build_market_regime_data(paths: ResolvedPaths) -> dict[str, Any]:
    price_ema_span = get_settings().analytics.price_ema_span
    price_path = paths.source / "US/stocks/price/D/raw.tsv"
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

    out_path = paths.dist / "US" / "market-regime.json"
    save_json(payload, out_path, indent=2)
    print(f"✓ Saved US market regime data -> {out_path}")
    return payload


def build_site(no_message: bool = False) -> None:
    print("🔨 Building site with Jinja2...")
    settings = get_settings()
    paths = settings.paths.resolve(settings.base_dir)
    pages = settings.pages

    if not pages:
        print("⚠️  설정된 페이지가 없습니다")
        return

    print(f"   Found {len(pages)} page(s) to generate")
    print(f"   Templates: {paths.templates}")
    print(f"   Data: {paths.data}")
    print(f"   Source: {paths.source}")
    print(f"   Output: {paths.output}")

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
    ) = load_and_clean_dataset(paths)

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
            json_output_path = paths.dist / region / "dashboard.json"
            save_json(filtered_data, json_output_path, indent=2)
            print(f"✓ Saved {region} dashboard data -> {json_output_path}")
    except Exception as e:  # noqa: BLE001 - continue building static pages even if dashboard fails
        print(f"❌ Error during dashboard analysis: {e}")
        dashboard_data = None

    try:
        build_market_regime_data(paths)
    except Exception as e:  # noqa: BLE001 - continue building static pages if regime JSON fails
        print(f"❌ Error building market regime data: {e}")

    env = Environment(loader=FileSystemLoader(paths.templates), autoescape=False)
    env.filters["tojson"] = lambda value: json.dumps(
        value, ensure_ascii=False, indent=None, separators=(",", ": ")
    )

    print("\n📄 Rendering pages from config...")
    for page_config in pages:
        try:
            render_page(env, page_config, paths)
        except Exception as e:  # noqa: BLE001 - continue rendering remaining pages
            print(f"❌ Error rendering {page_config.name}: {e}")

    print(f"\n📋 Converting TSV files from {paths.source}...")
    process_dist_files(paths)

    if dashboard_data and not no_message:
        try:
            print("\n📬 Sending Telegram dashboard summary...")
            send_telegram_dashboard_summary(dashboard_data)
            print("✓ Telegram dashboard summary sent.")
        except Exception as e:  # noqa: BLE001 - notification failure should not fail build artifact
            print(f"❌ Failed to send Telegram dashboard summary: {e}")

    print("\n✅ Build completed!")
    print(f"   Output: {paths.output}")
