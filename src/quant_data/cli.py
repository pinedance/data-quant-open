from __future__ import annotations

import argparse
from collections.abc import Sequence

from dotenv import load_dotenv

from quant_data.collectors.indicators import collect_indicators
from quant_data.collectors.listings import collect_listings
from quant_data.collectors.prices import collect_prices
from quant_data.collectors.stats import collect_trading_days
from quant_data.publishing.site_builder import build_site


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="app",
        description="Quant market data collection and static site builder.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # collect <resource>
    collect_parser = subparsers.add_parser("collect", help="Collect market and macro datasets.")
    collect_subparsers = collect_parser.add_subparsers(dest="resource", required=True)

    listings_parser = collect_subparsers.add_parser("listings", help="Collect listed ticker lists.")
    listings_parser.add_argument(
        "--market",
        choices=("kr", "us", "all"),
        default="all",
        help="Target market to collect (default: all).",
    )

    prices_parser = collect_subparsers.add_parser("prices", help="Collect daily ETF price series.")
    prices_parser.add_argument(
        "--market",
        choices=("kr", "us", "all"),
        default="all",
        help="Target market to collect (default: all).",
    )
    prices_parser.add_argument(
        "--include-recent",
        action="store_true",
        help="Also collect the recent KR close snapshot.",
    )

    indicators_parser = collect_subparsers.add_parser(
        "indicators", help="Collect market and macroeconomic indicators."
    )
    indicators_parser.add_argument(
        "--scope",
        choices=(
            "daily",
            "monthly",
            "markets",
            "kr-rates",
            "us-fx",
            "kr-macro",
            "kr-exports",
            "all",
        ),
        default="all",
        help="Indicator scope to collect (default: all).",
    )

    collect_subparsers.add_parser("stats", help="Collect market trading-day statistics.")

    # build <target>
    build_parser_cmd = subparsers.add_parser("build", help="Build derived site artifacts.")
    build_subparsers = build_parser_cmd.add_subparsers(dest="target", required=True)

    site_parser = build_subparsers.add_parser("site", help="Build static site pages and tables.")
    site_parser.add_argument(
        "--no-message",
        action="store_true",
        help="Skip Telegram dashboard summary notification.",
    )

    return parser


def dispatch(args: argparse.Namespace) -> int:
    if args.command == "collect":
        if args.resource == "listings":
            collect_listings(market=args.market)
            return 0
        if args.resource == "prices":
            collect_prices(market=args.market, include_recent=args.include_recent)
            return 0
        if args.resource == "indicators":
            collect_indicators(scope=args.scope)
            return 0
        if args.resource == "stats":
            collect_trading_days()
            return 0
    elif args.command == "build" and args.target == "site":
        build_site(no_message=args.no_message)
        return 0

    raise ValueError(f"Unsupported CLI arguments: {args!r}")


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)
    return dispatch(args)


if __name__ == "__main__":
    raise SystemExit(main())
