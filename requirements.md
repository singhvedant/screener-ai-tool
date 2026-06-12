# Requirements

## Runtime
- Python >= 3.11

## Core dependencies
- httpx >= 0.27
- pydantic >= 2.7
- beautifulsoup4 >= 4.12
- lxml >= 5.0
- typer >= 0.12
- rich >= 13.0
- mcp[cli] >= 1.2
- pandas >= 2.2
- pyarrow >= 16.0
- uvicorn >= 0.30

## Dev dependencies
- pytest >= 8.0
- pytest-asyncio >= 0.23
- respx >= 0.21
- pytest-timeout >= 2.3

## Setup
```bash
uv sync --extra dev
```

Or with pip:
```bash
pip install -e ".[dev]"
```
