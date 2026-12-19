# Pixel Watch 5 Live Stock Tracker (`WatchStocks`)

Standalone Wear OS app for Google Pixel Watch 5 featuring live stock tracking, intraday sparklines, a quick-glance Wear OS Tile, and multi-provider `.env` failover.

## Data Sources & `.env` Failover Order

1. **Finnhub (Main)** — Live REST quotes + WebSocket trade ticks (`FINNHUB_API_KEY`)
2. **Twelve Data (Backup)** — `TWELVE_DATA_API_KEY`
3. **Alpha Vantage (Backup)** — `ALPHA_VANTAGE_API_KEY`
4. **Financial Modeling Prep (Backup)** — `FMP_API_KEY`
5. **Polygon.io (Backup)** — `POLYGON_API_KEY`
6. **Tiingo IEX (Backup)** — `TIINGO_API_KEY`
7. **Marketstack (Backup)** — `MARKETSTACK_API_KEY`
8. **Yahoo Finance Chart API (Keyless Public)** — Live fallback + intraday sparkline points
9. **Stooq CSV (Keyless Public)** — Final fallback

## Quick Start

1. Edit [`Project.env`](../../Project.env) in the main `Project` / `Projects` folder and add your free API keys (starting with `FINNHUB_API_KEY`, plus any backup keys you want).
2. Rebuild and deploy directly to your ADB-connected Pixel Watch 5:
   ```bash
   chmod +x deploy.sh
   ./deploy.sh
   ```

## Run Unit Tests

```bash
JAVA_HOME=/home/linux/.local/jdks/jdk-17 ./gradlew testDebugUnitTest
```
