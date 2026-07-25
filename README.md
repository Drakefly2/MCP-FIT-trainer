# MCP FIT Trainer

MCP server for cycling coach - parses .fit files and exposes training metrics.

## Installation

```bash
pip install -e ".[dev]"
```

## Usage

```bash
mcp-fit-trainer
```

Set `FIT_DATA_DIR` environment variable to specify the directory containing .fit files.

## Configuration

Environment variables (see `src/mcp_fit_trainer/config.py` for defaults):

- `FIT_DATA_DIR` — directory scanned recursively for `.fit` files.
- `FIT_CACHE_PATH` — disposable SQLite cache of parsed activities (safe to delete).
- `RIDER_HISTORY_DB_PATH` — durable SQLite store for historized FTP/weight/HR max (never lost on cache reset).
- `RIDER_HISTORY_YAML_PATH` — optional one-time bulk import of rider history on first startup; see `rider_history.example.yaml`.

## Tests

```bash
pytest tests/ -v
```
