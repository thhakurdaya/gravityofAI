# India Market Trend Scanner

A dependency-free local dashboard that scans live Indian market index data, one-day market headlines and listed-company research pages.

## Run

1. Open PowerShell in this folder.
2. Run:

```powershell
powershell -ExecutionPolicy Bypass -File .\server.ps1
```

3. Open <http://127.0.0.1:8787/>.

The server caches scans for five minutes. Click **Scan live market** to force a refresh.

The company research panel accepts NSE/BSE company codes such as `ZENSARTECH`, `TCS`, `INFY` or `RELIANCE`. It loads the live public Screener company page, displays key ratios, profile, pros/cons, quarterly results and peer comparison, and provides a company-scoped local answer engine.

## Data sources

- Yahoo Finance chart endpoints for NIFTY 50, SENSEX, and NIFTY BANK latest available closes.
- Google News RSS queries for Indian market, RBI, Nifty, banking, IT, and energy headlines.
- Public Screener company pages for live company profiles, ratios, financial tables and peer comparison.

The dashboard combines index movement and headline sentiment into a simple bullish/bearish/neutral score. Company answers are grounded in parsed public page facts and are not a substitute for filing review or investment advice.
