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
# ==============================================================================
# Pixel Watch 5 Stock Tracker - API Keys & Runtime Configuration
# ==============================================================================
# Copy this file to .env and fill in your free public API keys.
# Keys are compiled safely into BuildConfig at build time (never committed to git).
# If a key is left blank, that provider is automatically skipped.
# Keyless public sources (Yahoo Finance, Stooq) work automatically as fallback.

# --- PRIMARY PROVIDER (Main Live REST + WebSocket) ---
# Get a free key at: https://finnhub.io/register
FINNHUB_API_KEY=

# --- BACKUP PUBLIC API KEY PROVIDERS (Tried in order if Finnhub fails/limits) ---
# Twelve Data (800 req/day free): https://twelvedata.com/pricing
TWELVE_DATA_API_KEY=

# Alpha Vantage (25 req/day free): https://www.alphavantage.co/support/#api-key
ALPHA_VANTAGE_API_KEY=

# Financial Modeling Prep (250 req/day free): https://site.financialmodelingprep.com/developer/docs
FMP_API_KEY=

# Polygon.io / Massive (5 req/min free): https://polygon.io/
POLYGON_API_KEY=

# Tiingo (IEX real-time free tier): https://api.tiingo.com/
TIINGO_API_KEY=

# Marketstack (100 req/mo free): https://marketstack.com/
MARKETSTACK_API_KEY=

# --- APP BEHAVIOR ---
# Comma-separated initial watchlist symbols
DEFAULT_WATCHLIST=

# Polling interval in seconds while watch app is open (15s REST + Finnhub WS live stream)
POLL_INTERVAL_SECONDS=

# Enable Finnhub WebSocket real-time tick-by-tick streaming when FINNHUB_API_KEY is set
ENABLE_FINNHUB_WS=

# Enable keyless public fallbacks (Yahoo Finance Chart API & Stooq CSV)
ENABLE_PUBLIC_KEYLESS_FALLBACK=
```

### `watch/pixel-watch-stocks/.env`

- **Create at:** `watch/pixel-watch-stocks/.env`
- **Example template:** `watch/pixel-watch-stocks/.env.example` (`cp watch/pixel-watch-stocks/.env.example watch/pixel-watch-stocks/.env`)
- **Note:** Locally configured as a symlink; create a regular file or symlink at this path.
- **Variables (11):** `FINNHUB_API_KEY`, `TWELVE_DATA_API_KEY`, `ALPHA_VANTAGE_API_KEY`, `FMP_API_KEY`, `POLYGON_API_KEY`, `TIINGO_API_KEY`, `MARKETSTACK_API_KEY`, `DEFAULT_WATCHLIST`, `POLL_INTERVAL_SECONDS`, `ENABLE_FINNHUB_WS`, `ENABLE_PUBLIC_KEYLESS_FALLBACK`

Template (values omitted for security):

```env
# ==============================================================================
# Pixel Watch 5 Stock Tracker - API Keys & Runtime Configuration
# ==============================================================================
# Copy this file to .env and fill in your free public API keys.
# Keys are compiled safely into BuildConfig at build time (never committed to git).
# If a key is left blank, that provider is automatically skipped.
# Keyless public sources (Yahoo Finance, Stooq) work automatically as fallback.

# --- PRIMARY PROVIDER (Main Live REST + WebSocket) ---
# Get a free key at: https://finnhub.io/register
FINNHUB_API_KEY=

# --- BACKUP PUBLIC API KEY PROVIDERS (Tried in order if Finnhub fails/limits) ---
# Twelve Data (800 req/day free): https://twelvedata.com/pricing
TWELVE_DATA_API_KEY=

# Alpha Vantage (25 req/day free): https://www.alphavantage.co/support/#api-key
ALPHA_VANTAGE_API_KEY=

# Financial Modeling Prep (250 req/day free): https://site.financialmodelingprep.com/developer/docs
FMP_API_KEY=

# Polygon.io / Massive (5 req/min free): https://polygon.io/
POLYGON_API_KEY=

# Tiingo (IEX real-time free tier): https://api.tiingo.com/
TIINGO_API_KEY=

# Marketstack (100 req/mo free): https://marketstack.com/
MARKETSTACK_API_KEY=

# --- APP BEHAVIOR ---
# Comma-separated initial watchlist symbols
DEFAULT_WATCHLIST=

# Polling interval in seconds while watch app is open (15s REST + Finnhub WS live stream)
POLL_INTERVAL_SECONDS=

# Enable Finnhub WebSocket real-time tick-by-tick streaming when FINNHUB_API_KEY is set
ENABLE_FINNHUB_WS=

# Enable keyless public fallbacks (Yahoo Finance Chart API & Stooq CSV)
ENABLE_PUBLIC_KEYLESS_FALLBACK=
```
