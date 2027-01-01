from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"

MarketProvider = Literal["naver", "yahoo"]
EcosCycle = Literal["D", "M", "Q"]


@dataclass(frozen=True)
class ResolvedPaths:
    templates: Path
    source: Path
    output: Path
    v2_subdir: str
    legacy_subdir: str

    @property
    def v2(self) -> Path:
        return self.output / self.v2_subdir

    @property
    def legacy(self) -> Path:
        return self.output / self.legacy_subdir


@dataclass(frozen=True)
class PathsConfig:
    templates: str
    source: str
    output: str
    v2_subdir: str
    legacy_subdir: str

    def resolve(self, base_dir: Path) -> ResolvedPaths:
        return ResolvedPaths(
            templates=base_dir / self.templates,
            source=base_dir / self.source,
            output=base_dir / self.output,
            v2_subdir=self.v2_subdir,
            legacy_subdir=self.legacy_subdir,
        )


@dataclass(frozen=True)
class DatasetSpec:
    path: str
    legacy_source: str | None = None


@dataclass(frozen=True)
class DatasetsConfig:
    kr_listings: DatasetSpec
    us_listings: DatasetSpec
    trading_days: DatasetSpec
    kr_daily_prices: DatasetSpec
    kr_daily_recent_prices: DatasetSpec
    us_daily_prices: DatasetSpec
    global_daily_markets: DatasetSpec
    kr_daily_rates: DatasetSpec
    kr_monthly_macro: DatasetSpec
    kr_quarterly_macro: DatasetSpec
    kr_monthly_exports: DatasetSpec
    us_daily_fx: DatasetSpec

    def all_datasets(self) -> tuple[tuple[str, DatasetSpec], ...]:
        return (
            ("kr_listings", self.kr_listings),
            ("us_listings", self.us_listings),
            ("trading_days", self.trading_days),
            ("kr_daily_prices", self.kr_daily_prices),
            ("kr_daily_recent_prices", self.kr_daily_recent_prices),
            ("us_daily_prices", self.us_daily_prices),
            ("global_daily_markets", self.global_daily_markets),
            ("kr_daily_rates", self.kr_daily_rates),
            ("kr_monthly_macro", self.kr_monthly_macro),
            ("kr_quarterly_macro", self.kr_quarterly_macro),
            ("kr_monthly_exports", self.kr_monthly_exports),
            ("us_daily_fx", self.us_daily_fx),
        )

    def tsv_datasets(self) -> tuple[tuple[str, DatasetSpec], ...]:
        return tuple(
            (name, spec) for name, spec in self.all_datasets() if spec.path.endswith(".tsv")
        )

    def find_by_path(self, rel_path: str) -> DatasetSpec | None:
        normalized = rel_path.replace("\\", "/")
        for _name, spec in self.all_datasets():
            if spec.path == normalized:
                return spec
        return None


def resolve_dataset_path(source_dir: Path, spec: DatasetSpec) -> Path | None:
    """Resolve dataset file under source_dir: canonical path first, then legacy_source fallback."""
    canonical = source_dir / spec.path
    if canonical.exists():
        return canonical
    if spec.legacy_source:
        legacy = source_dir / spec.legacy_source
        if legacy.exists():
            print(
                f"ℹ️  Using legacy dataset path {spec.legacy_source} "
                f"(canonical {spec.path} not found yet)"
            )
            return legacy
    return None


@dataclass(frozen=True)
class PageColumn:
    key: str
    label: str


@dataclass(frozen=True)
class PageConfig:
    name: str
    title: str
    data_file: str
    template: str
    data_key: str | None = None
    region: str | None = None
    columns: tuple[PageColumn, ...] = ()


@dataclass(frozen=True)
class FallbackUrlsConfig:
    kr_daily_prices: str
    us_daily_prices: str


@dataclass(frozen=True)
class SiteConfig:
    base_url: str
    fallback_urls: FallbackUrlsConfig


@dataclass(frozen=True)
class AnalyticsConfig:
    price_ema_span: int
    recent_days_count: int
    ma_short_window: int
    ma_long_window: int
    rsi_period: int
    rsi_signal_period: int
    sigma_threshold: float


@dataclass(frozen=True)
class CollectionConfig:
    price_history_months: int
    max_worker_threads: int
    min_data_points: int
    success_rate_warning_threshold: float
    trading_days_history_years: int
    weeks_per_year: int
    msg_separator_width: int
    kr_rates_lookback_days: int
    kr_rates_forward_days: int
    kr_macro_start_month: str
    kr_macro_forward_days: int


@dataclass(frozen=True)
class SheetSpec:
    sheet_id: str
    sheet_name: str


@dataclass(frozen=True)
class TickerSheetsConfig:
    kr_prices: SheetSpec
    us_prices: SheetSpec
    us_daily_fx: SheetSpec
    kr_monthly_exports: SheetSpec


@dataclass(frozen=True)
class DailyMarketSpec:
    name: str
    provider: MarketProvider
    url: str | None = None
    keys: tuple[str, ...] = ()
    ticker: str | None = None


@dataclass(frozen=True)
class EcosIndicatorSpec:
    name: str
    category: tuple[str, ...]
    table_code: str
    item_code1: str
    cycle: EcosCycle
    item_code2: str | None = None


@dataclass(frozen=True)
class SourcesConfig:
    ticker_sheets: TickerSheetsConfig
    daily_markets: tuple[DailyMarketSpec, ...]
    kr_daily_rates: tuple[EcosIndicatorSpec, ...]
    kr_monthly_macro: tuple[EcosIndicatorSpec, ...]


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    paths: PathsConfig
    datasets: DatasetsConfig
    pages: tuple[PageConfig, ...]
    site: SiteConfig
    analytics: AnalyticsConfig
    collection: CollectionConfig
    sources: SourcesConfig


def _require_mapping(parent: dict[str, Any], key: str, ctx: str) -> dict[str, Any]:
    if key not in parent or not isinstance(parent[key], dict):
        raise ValueError(f"Missing or invalid mapping '{ctx}.{key}' in config.yaml")
    return parent[key]


def _require_list(parent: dict[str, Any], key: str, ctx: str) -> list[Any]:
    if key not in parent or not isinstance(parent[key], list):
        raise ValueError(f"Missing or invalid list '{ctx}.{key}' in config.yaml")
    return parent[key]


def _require_str(parent: dict[str, Any], key: str, ctx: str) -> str:
    value = parent.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid string '{ctx}.{key}' in config.yaml")
    return value


def _require_int(parent: dict[str, Any], key: str, ctx: str) -> int:
    value = parent.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"Missing or invalid int '{ctx}.{key}' in config.yaml")
    return value


def _require_float(parent: dict[str, Any], key: str, ctx: str) -> float:
    value = parent.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"Missing or invalid float '{ctx}.{key}' in config.yaml")
    return float(value)


def _parse_dataset_spec(datasets_raw: dict[str, Any], key: str) -> DatasetSpec:
    ctx = f"datasets.{key}"
    raw = _require_mapping(datasets_raw, key, "datasets")
    path = _require_str(raw, "path", ctx)
    if Path(path).is_absolute() or ".." in Path(path).parts:
        raise ValueError(f"Dataset path must be relative without '..' at '{ctx}.path': {path}")
    legacy_source_raw = raw.get("legacy_source")
    legacy_source: str | None = None
    if legacy_source_raw is not None:
        if not isinstance(legacy_source_raw, str) or not legacy_source_raw.strip():
            raise ValueError(f"Invalid optional string '{ctx}.legacy_source' in config.yaml")
        if Path(legacy_source_raw).is_absolute() or ".." in Path(legacy_source_raw).parts:
            raise ValueError(
                f"Legacy source path must be relative without '..' at '{ctx}.legacy_source': "
                f"{legacy_source_raw}"
            )
        legacy_source = legacy_source_raw
    return DatasetSpec(path=path, legacy_source=legacy_source)


def _parse_sheet_spec(raw: dict[str, Any], ctx: str) -> SheetSpec:
    return SheetSpec(
        sheet_id=_require_str(raw, "sheet_id", ctx),
        sheet_name=_require_str(raw, "sheet_name", ctx),
    )


def _parse_daily_market(raw: Any, idx: int) -> DailyMarketSpec:
    ctx = f"sources.daily_markets[{idx}]"
    if not isinstance(raw, dict):
        raise TypeError(f"Expected mapping at '{ctx}'")
    name = _require_str(raw, "name", ctx)
    provider = _require_str(raw, "provider", ctx)
    if provider == "naver":
        url = _require_str(raw, "url", ctx)
        keys_raw = _require_list(raw, "keys", ctx)
        if not all(isinstance(k, str) and k for k in keys_raw):
            raise ValueError(f"Invalid string list '{ctx}.keys'")
        return DailyMarketSpec(name=name, provider="naver", url=url, keys=tuple(keys_raw))
    if provider == "yahoo":
        ticker = _require_str(raw, "ticker", ctx)
        return DailyMarketSpec(name=name, provider="yahoo", ticker=ticker)
    raise ValueError(f"Invalid provider '{provider}' at '{ctx}' (expected 'naver' or 'yahoo')")


def _parse_ecos_indicator(raw: Any, ctx: str) -> EcosIndicatorSpec:
    if not isinstance(raw, dict):
        raise TypeError(f"Expected mapping at '{ctx}'")
    cycle = _require_str(raw, "cycle", ctx)
    if cycle not in ("D", "M", "Q"):
        raise ValueError(f"Invalid cycle '{cycle}' at '{ctx}' (expected 'D', 'M', or 'Q')")
    category_raw = _require_list(raw, "category", ctx)
    if not all(isinstance(c, str) for c in category_raw):
        raise ValueError(f"Invalid string list '{ctx}.category'")
    item_code2 = raw.get("item_code2")
    if item_code2 is not None and not isinstance(item_code2, str):
        raise ValueError(f"Invalid optional string '{ctx}.item_code2'")
    return EcosIndicatorSpec(
        name=_require_str(raw, "name", ctx),
        category=tuple(category_raw),
        table_code=_require_str(raw, "table_code", ctx),
        item_code1=_require_str(raw, "item_code1", ctx),
        cycle=cycle,  # type: ignore[arg-type]
        item_code2=item_code2,
    )


def load_settings(config_path: Path | None = None) -> Settings:
    """Load and validate config.yaml into an immutable Settings object."""
    path = config_path if config_path is not None else DEFAULT_CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if not isinstance(raw, dict):
        raise TypeError(f"Config root must be a mapping in {path}")

    paths_raw = _require_mapping(raw, "paths", "root")
    paths = PathsConfig(
        templates=_require_str(paths_raw, "templates", "paths"),
        source=_require_str(paths_raw, "source", "paths"),
        output=_require_str(paths_raw, "output", "paths"),
        v2_subdir=_require_str(paths_raw, "v2_subdir", "paths"),
        legacy_subdir=_require_str(paths_raw, "legacy_subdir", "paths"),
    )

    datasets_raw = _require_mapping(raw, "datasets", "root")
    datasets = DatasetsConfig(
        kr_listings=_parse_dataset_spec(datasets_raw, "kr_listings"),
        us_listings=_parse_dataset_spec(datasets_raw, "us_listings"),
        trading_days=_parse_dataset_spec(datasets_raw, "trading_days"),
        kr_daily_prices=_parse_dataset_spec(datasets_raw, "kr_daily_prices"),
        kr_daily_recent_prices=_parse_dataset_spec(datasets_raw, "kr_daily_recent_prices"),
        us_daily_prices=_parse_dataset_spec(datasets_raw, "us_daily_prices"),
        global_daily_markets=_parse_dataset_spec(datasets_raw, "global_daily_markets"),
        kr_daily_rates=_parse_dataset_spec(datasets_raw, "kr_daily_rates"),
        kr_monthly_macro=_parse_dataset_spec(datasets_raw, "kr_monthly_macro"),
        kr_quarterly_macro=_parse_dataset_spec(datasets_raw, "kr_quarterly_macro"),
        kr_monthly_exports=_parse_dataset_spec(datasets_raw, "kr_monthly_exports"),
        us_daily_fx=_parse_dataset_spec(datasets_raw, "us_daily_fx"),
    )

    pages_raw = _require_list(raw, "pages", "root")
    pages: list[PageConfig] = []
    for i, p in enumerate(pages_raw):
        ctx = f"pages[{i}]"
        if not isinstance(p, dict):
            raise TypeError(f"Expected mapping at '{ctx}'")
        cols: list[PageColumn] = []
        if "columns" in p:
            cols_raw = _require_list(p, "columns", ctx)
            for j, c in enumerate(cols_raw):
                c_ctx = f"{ctx}.columns[{j}]"
                if not isinstance(c, dict):
                    raise TypeError(f"Expected mapping at '{c_ctx}'")
                cols.append(
                    PageColumn(
                        key=_require_str(c, "key", c_ctx),
                        label=_require_str(c, "label", c_ctx),
                    )
                )
        data_key = p.get("data_key")
        region = p.get("region")
        pages.append(
            PageConfig(
                name=_require_str(p, "name", ctx),
                title=_require_str(p, "title", ctx),
                data_file=_require_str(p, "data_file", ctx),
                template=_require_str(p, "template", ctx),
                data_key=data_key if isinstance(data_key, str) else None,
                region=region if isinstance(region, str) else None,
                columns=tuple(cols),
            )
        )

    site_raw = _require_mapping(raw, "site", "root")
    fallback_raw = _require_mapping(site_raw, "fallback_urls", "site")
    site = SiteConfig(
        base_url=_require_str(site_raw, "base_url", "site"),
        fallback_urls=FallbackUrlsConfig(
            kr_daily_prices=_require_str(fallback_raw, "kr_daily_prices", "site.fallback_urls"),
            us_daily_prices=_require_str(fallback_raw, "us_daily_prices", "site.fallback_urls"),
        ),
    )

    analytics_raw = _require_mapping(raw, "analytics", "root")
    analytics = AnalyticsConfig(
        price_ema_span=_require_int(analytics_raw, "price_ema_span", "analytics"),
        recent_days_count=_require_int(analytics_raw, "recent_days_count", "analytics"),
        ma_short_window=_require_int(analytics_raw, "ma_short_window", "analytics"),
        ma_long_window=_require_int(analytics_raw, "ma_long_window", "analytics"),
        rsi_period=_require_int(analytics_raw, "rsi_period", "analytics"),
        rsi_signal_period=_require_int(analytics_raw, "rsi_signal_period", "analytics"),
        sigma_threshold=_require_float(analytics_raw, "sigma_threshold", "analytics"),
    )

    collection_raw = _require_mapping(raw, "collection", "root")
    collection = CollectionConfig(
        price_history_months=_require_int(collection_raw, "price_history_months", "collection"),
        max_worker_threads=_require_int(collection_raw, "max_worker_threads", "collection"),
        min_data_points=_require_int(collection_raw, "min_data_points", "collection"),
        success_rate_warning_threshold=_require_float(
            collection_raw, "success_rate_warning_threshold", "collection"
        ),
        trading_days_history_years=_require_int(
            collection_raw, "trading_days_history_years", "collection"
        ),
        weeks_per_year=_require_int(collection_raw, "weeks_per_year", "collection"),
        msg_separator_width=_require_int(collection_raw, "msg_separator_width", "collection"),
        kr_rates_lookback_days=_require_int(collection_raw, "kr_rates_lookback_days", "collection"),
        kr_rates_forward_days=_require_int(collection_raw, "kr_rates_forward_days", "collection"),
        kr_macro_start_month=_require_str(collection_raw, "kr_macro_start_month", "collection"),
        kr_macro_forward_days=_require_int(collection_raw, "kr_macro_forward_days", "collection"),
    )

    sources_raw = _require_mapping(raw, "sources", "root")
    sheets_raw = _require_mapping(sources_raw, "ticker_sheets", "sources")
    ticker_sheets = TickerSheetsConfig(
        kr_prices=_parse_sheet_spec(
            _require_mapping(sheets_raw, "kr_prices", "sources.ticker_sheets"),
            "sources.ticker_sheets.kr_prices",
        ),
        us_prices=_parse_sheet_spec(
            _require_mapping(sheets_raw, "us_prices", "sources.ticker_sheets"),
            "sources.ticker_sheets.us_prices",
        ),
        us_daily_fx=_parse_sheet_spec(
            _require_mapping(sheets_raw, "us_daily_fx", "sources.ticker_sheets"),
            "sources.ticker_sheets.us_daily_fx",
        ),
        kr_monthly_exports=_parse_sheet_spec(
            _require_mapping(sheets_raw, "kr_monthly_exports", "sources.ticker_sheets"),
            "sources.ticker_sheets.kr_monthly_exports",
        ),
    )

    daily_markets = tuple(
        _parse_daily_market(item, i)
        for i, item in enumerate(_require_list(sources_raw, "daily_markets", "sources"))
    )
    kr_daily_rates = tuple(
        _parse_ecos_indicator(item, f"sources.kr_daily_rates[{i}]")
        for i, item in enumerate(_require_list(sources_raw, "kr_daily_rates", "sources"))
    )
    kr_monthly_macro = tuple(
        _parse_ecos_indicator(item, f"sources.kr_monthly_macro[{i}]")
        for i, item in enumerate(_require_list(sources_raw, "kr_monthly_macro", "sources"))
    )

    return Settings(
        base_dir=path.resolve().parent,
        paths=paths,
        datasets=datasets,
        pages=tuple(pages),
        site=site,
        analytics=analytics,
        collection=collection,
        sources=SourcesConfig(
            ticker_sheets=ticker_sheets,
            daily_markets=daily_markets,
            kr_daily_rates=kr_daily_rates,
            kr_monthly_macro=kr_monthly_macro,
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings loaded from the repository's config.yaml."""
    return load_settings()
