from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from quant_data.config import get_settings


def get_output_root() -> Path:
    settings = get_settings()
    return settings.paths.resolve(settings.base_dir).source


def get_output_path(subdir: str, filename: str, output_root: Path | None = None) -> Path:
    """Return output file path under output root, creating parent directories."""
    root = output_root if output_root is not None else get_output_root()
    base_path = root / subdir
    base_path.mkdir(parents=True, exist_ok=True)
    return base_path / filename


def save_df_as_html_table(df: pd.DataFrame, output_path: Path | str) -> None:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    html_table = df.to_html(na_rep="")
    with path.open("w", encoding="utf-8") as fl:
        fl.write(html_table)


def save_df_as_tsv(df: pd.DataFrame, output_path: Path | str) -> None:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, sep="\t", encoding="utf-8", index=True)


def load_json(filepath: Path | str) -> Any:
    path = Path(filepath)
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_json(data: Any, output_path: Path | str, indent: int | None = 2) -> None:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
