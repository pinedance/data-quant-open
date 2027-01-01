"""Isolated legacy compatibility publisher for the frozen `/dist/` URL surface.

To retire `/dist/` in the future: delete this module, remove its call in
`site_builder.build_site()`, and remove `legacy_subdir` from `config.yaml`.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from jinja2 import Environment

from quant_data.analytics.metrics import MOMENTUM_KEYS
from quant_data.config import (
    PageColumn,
    PageConfig,
    ResolvedPaths,
    Settings,
    resolve_dataset_path,
)
from quant_data.publishing.site_builder import render_page

LEGACY_PAGES: tuple[tuple[PageConfig, str], ...] = (
    (
        PageConfig(
            name="CompanyList",
            title="Company List Table",
            data_file="../KR/data/stocklist.json",
            data_key="Co",
            template="table",
            columns=(
                PageColumn(key="cd", label="TICKER"),
                PageColumn(key="nm", label="NAME"),
                PageColumn(key="gb", label="GROUP"),
            ),
        ),
        "dataset:kr_listings",
    ),
    (
        PageConfig(
            name="misc",
            title="Miscellaneous Data Table",
            data_file="misc.json",
            template="table",
            columns=(
                PageColumn(key="key", label="Key"),
                PageColumn(key="value", label="Value"),
            ),
        ),
        "dataset:trading_days",
    ),
    (
        PageConfig(
            name="US/dashboard",
            title="US Market Status Today",
            data_file="US/dashboard.json",
            template="dashboard",
            region="US",
        ),
        "v2:dashboards/us/overview.json",
    ),
    (
        PageConfig(
            name="KR/dashboard",
            title="KR Market Status Today",
            data_file="KR/dashboard.json",
            template="dashboard",
            region="KR",
        ),
        "v2:dashboards/kr/overview.json",
    ),
    (
        PageConfig(
            name="US/market-regime",
            title="US Market Regime (TIP Average Momentum)",
            data_file="US/market-regime.json",
            template="market_regime",
            region="US",
        ),
        "v2:dashboards/us/market-regime.json",
    ),
)

LEGACY_RAW_TABLE_MAP: tuple[tuple[str, str], ...] = (
    ("equities/kr/price/daily/close.html", "KR/stocks/price/D/raw.html"),
    ("equities/kr/price/daily/recent.html", "KR/stocks/price/D/raw-nv.html"),
    ("equities/us/price/daily/close.html", "US/stocks/price/D/raw.html"),
    ("macro/global/markets/daily/close.html", "KR/economy/D/markets.html"),
    ("macro/kr/rates/daily/yields.html", "KR/economy/D/ECOS.html"),
    ("macro/kr/indicators/monthly/core.html", "KR/economy/M/ECOS.html"),
    ("macro/kr/indicators/quarterly/core.html", "KR/economy/Q/ECOS.html"),
    ("macro/kr/exports/monthly/daily-avg.html", "KR/economy/M/average-daily-exports.html"),
    ("macro/us/fx/daily/rates.html", "US/economy/D/data.html"),
)


def legacy_derived_table_map(region: str) -> tuple[tuple[str, str], ...]:
    reg = region.lower()
    pairs: list[tuple[str, str]] = [
        (f"equities/{reg}/price/daily/ema3.html", f"{region}/stocks/price/D/ema3.html"),
        (f"equities/{reg}/price/daily/close-300.html", f"{region}/stocks/price/D/raw-300.html"),
        (f"equities/{reg}/price/daily/ema3-300.html", f"{region}/stocks/price/D/ema3-300.html"),
        (f"equities/{reg}/price/monthly/close-eom.html", f"{region}/stocks/price/M/raw-eom.html"),
        (f"equities/{reg}/price/monthly/ema3-eom.html", f"{region}/stocks/price/M/ema3-eom.html"),
        (
            f"equities/{reg}/price/monthly/close-current.html",
            f"{region}/stocks/price/M/raw-current.html",
        ),
        (
            f"equities/{reg}/price/monthly/ema3-current.html",
            f"{region}/stocks/price/M/ema3-current.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/close-current-line.html",
            f"{region}/stocks/signals/MACD/M/raw-current-line.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/close-current-histogram.html",
            f"{region}/stocks/signals/MACD/M/raw-current-histogram.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/ema3-current-line.html",
            f"{region}/stocks/signals/MACD/M/ema3-current-line.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/ema3-current-histogram.html",
            f"{region}/stocks/signals/MACD/M/ema3-current-histogram.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/close-eom-line.html",
            f"{region}/stocks/signals/MACD/M/raw-eom-line.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/close-eom-histogram.html",
            f"{region}/stocks/signals/MACD/M/raw-eom-histogram.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/ema3-eom-line.html",
            f"{region}/stocks/signals/MACD/M/ema3-eom-line.html",
        ),
        (
            f"equities/{reg}/signals/macd/monthly/ema3-eom-histogram.html",
            f"{region}/stocks/signals/MACD/M/ema3-eom-histogram.html",
        ),
    ]
    for key in MOMENTUM_KEYS:
        k_lower = key.lower()
        pairs.append(
            (
                f"equities/{reg}/signals/momentum/{k_lower}/daily/close.html",
                f"{region}/stocks/signals/momentum/{key}/D/raw.html",
            )
        )
        pairs.append(
            (
                f"equities/{reg}/signals/momentum/{k_lower}/daily/ema3.html",
                f"{region}/stocks/signals/momentum/{key}/D/ema3.html",
            )
        )
    return tuple(pairs)


def _resolve_legacy_page_source(
    source_ref: str, paths: ResolvedPaths, settings: Settings
) -> Path | None:
    if source_ref.startswith("dataset:"):
        dataset_key = source_ref.removeprefix("dataset:")
        spec = getattr(settings.datasets, dataset_key)
        return resolve_dataset_path(paths.source, spec)
    if source_ref.startswith("v2:"):
        candidate = paths.v2 / source_ref.removeprefix("v2:")
        return candidate if candidate.exists() else None
    raise ValueError(f"Unsupported legacy page source reference: {source_ref}")


def publish_legacy_surface(
    env: Environment,
    paths: ResolvedPaths,
    settings: Settings,
) -> tuple[int, int]:
    """Render frozen `/dist/` pages and copy table HTMLs from `_public/v2/`."""
    paths.legacy.mkdir(parents=True, exist_ok=True)

    for page_config, source_ref in LEGACY_PAGES:
        data_path = _resolve_legacy_page_source(source_ref, paths, settings)
        try:
            render_page(
                env,
                page_config,
                source_dir=paths.source,
                output_dir=paths.legacy,
                datasets=settings.datasets,
                extra_context=None,
                explicit_data_path=data_path,
            )
        except Exception as e:  # noqa: BLE001 - continue publishing remaining legacy pages
            print(f"❌ Error rendering legacy page {page_config.name}: {e}")

    all_mappings = (
        LEGACY_RAW_TABLE_MAP + legacy_derived_table_map("US") + legacy_derived_table_map("KR")
    )
    copied = 0
    skipped = 0
    for src_rel, dst_rel in all_mappings:
        src = paths.v2 / src_rel
        if not src.exists():
            print(f"ℹ️  Skipping legacy alias {dst_rel} (source {src_rel} not present)")
            skipped += 1
            continue
        dst = paths.legacy / dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1

    print(f"   Total legacy dist tables: {copied} copied, {skipped} skipped")
    return copied, skipped
