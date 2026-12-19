<!-- generated-by: github-uploader -->
# Environment Setup (`.env`) — Projects

Local `.env` file(s) were automatically excluded and ignored during upload so API keys, credentials, and local settings are never committed or pushed to GitHub.

## What to Do

1. **Create the `.env` file(s)** at the path(s) listed below in your local copy of this repository.
   - If an example file (such as `.env.example`) exists in the same folder, copy it first (for example: `cp .env.example .env`).
   - Otherwise, create a new `.env` file using the template block below.
2. **Fill in your own values / API keys** for the variables your setup requires.
3. **Keep `.env` untracked**: `.gitignore` is configured to ignore `.env` files so local secrets stay out of git commits.

## Excluded Environment Files

### `Project.env`

- **Create at:** `Project.env`
- **Variables (11):** `FINNHUB_API_KEY`, `TWELVE_DATA_API_KEY`, `ALPHA_VANTAGE_API_KEY`, `FMP_API_KEY`, `POLYGON_API_KEY`, `TIINGO_API_KEY`, `MARKETSTACK_API_KEY`, `DEFAULT_WATCHLIST`, `POLL_INTERVAL_SECONDS`, `ENABLE_FINNHUB_WS`, `ENABLE_PUBLIC_KEYLESS_FALLBACK`

Template (values omitted for security):

```env
# Pixel Watch 5 Stock Tracker Configuration
# Add your Finnhub key as main and any backup API keys below, then run ./deploy.sh
# Leave blank to use keyless public data sources (Yahoo Finance / Stooq) immediately.

FINNHUB_API_KEY=
TWELVE_DATA_API_KEY=
ALPHA_VANTAGE_API_KEY=
FMP_API_KEY=
POLYGON_API_KEY=
TIINGO_API_KEY=
MARKETSTACK_API_KEY=

DEFAULT_WATCHLIST=
POLL_INTERVAL_SECONDS=
ENABLE_FINNHUB_WS=
ENABLE_PUBLIC_KEYLESS_FALLBACK=
```

### `watch/pixel-watch-stocks/.env`

- **Create at:** `watch/pixel-watch-stocks/.env`
- **Example template:** `watch/pixel-watch-stocks/.env.example` (`cp watch/pixel-watch-stocks/.env.example watch/pixel-watch-stocks/.env`)
- **Note:** Locally configured as a symlink; create a regular file or symlink at this path.
- **Variables (11):** `FINNHUB_API_KEY`, `TWELVE_DATA_API_KEY`, `ALPHA_VANTAGE_API_KEY`, `FMP_API_KEY`, `POLYGON_API_KEY`, `TIINGO_API_KEY`, `MARKETSTACK_API_KEY`, `DEFAULT_WATCHLIST`, `POLL_INTERVAL_SECONDS`, `ENABLE_FINNHUB_WS`, `ENABLE_PUBLIC_KEYLESS_FALLBACK`

Template (values omitted for security):

```env
# Pixel Watch 5 Stock Tracker Configuration
# Add your Finnhub key as main and any backup API keys below, then run ./deploy.sh
# Leave blank to use keyless public data sources (Yahoo Finance / Stooq) immediately.

FINNHUB_API_KEY=
TWELVE_DATA_API_KEY=
ALPHA_VANTAGE_API_KEY=
FMP_API_KEY=
POLYGON_API_KEY=
TIINGO_API_KEY=
MARKETSTACK_API_KEY=

DEFAULT_WATCHLIST=
POLL_INTERVAL_SECONDS=
ENABLE_FINNHUB_WS=
ENABLE_PUBLIC_KEYLESS_FALLBACK=
```
