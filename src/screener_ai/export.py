"""Export pydantic models (or bulk-fetch dicts) to JSON/CSV/parquet files."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel

from .models import FinancialTable, PriceHistory

logger = logging.getLogger("screener_ai.export")


def _to_dataframe(data: Any) -> pd.DataFrame:
    """Best-effort conversion of supported data shapes to a tabular DataFrame."""
    if isinstance(data, PriceHistory):
        rows = [point.model_dump(mode="json") for point in data.points]
        return pd.DataFrame(rows)

    if isinstance(data, FinancialTable):
        df = pd.DataFrame(data.rows).T
        df.columns = data.columns[: df.shape[1]]
        df.index.name = "metric"
        return df.reset_index()

    if isinstance(data, dict):
        # bulk_fetch-style dict: {symbol: model | {"error": str}}
        records: list[dict[str, Any]] = []
        for symbol, value in data.items():
            if isinstance(value, BaseModel):
                record = value.model_dump(mode="json")
            elif isinstance(value, dict):
                record = dict(value)
            else:
                record = {"value": value}
            record_with_symbol = {"symbol": symbol, **record}
            records.append(record_with_symbol)
        return pd.DataFrame(records)

    if isinstance(data, list):
        records = []
        for item in data:
            if isinstance(item, BaseModel):
                records.append(item.model_dump(mode="json"))
            else:
                records.append(item)
        return pd.DataFrame(records)

    if isinstance(data, BaseModel):
        return pd.DataFrame([data.model_dump(mode="json")])

    raise ValueError(f"Cannot convert data of type {type(data)!r} to a DataFrame")


def export_data(data: Any, path: Path, fmt: Literal["json", "csv", "parquet"] = "json") -> Path:
    """Export ``data`` to ``path`` in the given format and return the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "json":
        if isinstance(data, BaseModel):
            payload: Any = data.model_dump(mode="json")
        elif isinstance(data, dict):
            payload = {
                key: (value.model_dump(mode="json") if isinstance(value, BaseModel) else value)
                for key, value in data.items()
            }
        elif isinstance(data, list):
            payload = [
                item.model_dump(mode="json") if isinstance(item, BaseModel) else item for item in data
            ]
        else:
            payload = data
        path.write_text(json.dumps(payload, indent=2, default=str))
        return path

    df = _to_dataframe(data)

    if fmt == "csv":
        df.to_csv(path, index=False)
    elif fmt == "parquet":
        df.to_parquet(path, index=False)
    else:
        raise ValueError(f"Unknown export format: {fmt!r}")

    return path


__all__ = ["export_data"]
