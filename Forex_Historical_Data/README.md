# Forex Historical Data (M1 base)

Historical FX data collection for backtesting, stored separately from the OTC scanner project.

## Collection settings

- **Source:** [ForexSB Historical Forex Data](https://forexsb.com/historical-forex-data), compiled from Dukascopy data.
- **Symbols:** AUDCAD, AUDCHF, AUDJPY, AUDUSD, CADCHF, CADJPY, EURCHF, EURJPY, EURUSD, USDCAD, USDCHF, USDJPY.
- **Requested period:** 2026-06-04 through 2026-12-04 inclusive.
- **Base timeframe:** M1.
- **Timezone:** `Africa/Cairo` (Egypt local time, including daylight-saving offset changes).
- **Derived timeframes:** M5, M15, M30, H1, H4.

## Folder layout

```
Forex_Historical_Data/
  README.md
  download_forex_data.py
  manifest.json
  data/
    AUDCAD/
      AUDCAD_M1.csv
      AUDCAD_M5.csv
      AUDCAD_M15.csv
      AUDCAD_M30.csv
      AUDCAD_H1.csv
      AUDCAD_H4.csv
    ... (one folder per symbol)
```

Each CSV includes `timestamp_cairo`, `timestamp_utc`, `open`, `high`, `low`, `close`, `tick_volume`, and `spread_points`.

## Run manually

Requires Python 3.9+ (no third-party packages):

```bash
python Forex_Historical_Data/download_forex_data.py
```

The script downloads M1 binary bars from ForexSB, filters the requested local-date range, converts timestamps to Cairo time, and derives all other timeframes from M1. It does not fabricate missing bars. Results and coverage details are written to `manifest.json`.

## GitHub Actions

The workflow **Collect Forex Historical Data** can be started manually from the repository's Actions tab. It downloads the data and commits the generated CSV files and manifest back to the repository.

## Important backtesting notes

- ForexSB states that its historical bars are compiled from Dukascopy tick data. These prices are not guaranteed to match another broker (including IC Markets) exactly.
- Tick volume is not centralized traded volume in spot FX.
- The requested end date is inclusive; the script uses the next Cairo midnight as the exclusive boundary.
- Review `manifest.json` before backtesting. It records actual first/last bars and whether each symbol reached both requested date boundaries.
- Spread, slippage, payout/expiry assumptions, and broker execution differences must be modeled separately where relevant.
