#!/usr/bin/env python3
"""Collect ForexSB/Dukascopy M1 bars and derive Cairo-timeframe CSVs."""

import csv
import gzip
import json
import struct
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_URL = "https://data.forexsb.com/datafeed/data/dukascopy"
INFO_URL = "https://data.forexsb.com/datafeed/info/premium.json.gz"
SYMBOLS = [
    "AUDCAD", "AUDCHF", "AUDJPY", "AUDUSD",
    "CADCHF", "CADJPY", "EURCHF", "EURJPY",
    "EURUSD", "USDCAD", "USDCHF", "USDJPY",
]
START_LOCAL = datetime(2026, 6, 4, 0, 0, tzinfo=ZoneInfo("Africa/Cairo"))
END_LOCAL_EXCLUSIVE = datetime(2026, 12, 5, 0, 0, tzinfo=ZoneInfo("Africa/Cairo"))
TZ = ZoneInfo("Africa/Cairo")
UTC = timezone.utc
PERIODS = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"


def get_bytes(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 ForexHistoricalResearch/1.0"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read()


def load_metadata():
    raw = gzip.decompress(get_bytes(INFO_URL))
    return json.loads(raw)


def parse_m1(raw, meta):
    # ForexSB's DukasCopy feed uses 28-byte records (incl. spread), or 24-byte records.
    if len(raw) % 28 == 0:
        record_size, with_spread = 28, True
    elif len(raw) % 24 == 0:
        record_size, with_spread = 24, False
    else:
        raise ValueError(f"Unrecognized M1 binary length: {len(raw)} bytes")

    price_scale = int(meta["priceScale"])
    volume_scale = max(1, int(meta.get("volumeScale", 1)))
    epoch_2000 = int(datetime(2000, 1, 1, tzinfo=UTC).timestamp())
    start_ts = int(START_LOCAL.astimezone(UTC).timestamp())
    end_ts = int(END_LOCAL_EXCLUSIVE.astimezone(UTC).timestamp())
    bars = []
    seen = set()
    duplicates = 0

    for offset in range(0, len(raw), record_size):
        if with_spread:
            minute, op, hi, lo, cl, vol, spread = struct.unpack_from("<iiiiiii", raw, offset)
        else:
            minute, op, hi, lo, cl, vol = struct.unpack_from("<iiiiii", raw, offset)
            spread = 0
        ts = epoch_2000 + minute * 60
        if ts < start_ts or ts >= end_ts:
            continue
        if ts in seen:
            duplicates += 1
            continue
        seen.add(ts)
        row = {
            "ts": ts,
            "open": op / price_scale,
            "high": hi / price_scale,
            "low": lo / price_scale,
            "close": cl / price_scale,
            "tick_volume": max(0, vol) // volume_scale,
            "spread_points": spread,
        }
        if row["high"] < max(row["open"], row["close"], row["low"]) or row["low"] > min(row["open"], row["close"], row["high"]):
            raise ValueError(f"Invalid OHLC values at epoch {ts}")
        bars.append(row)

    bars.sort(key=lambda x: x["ts"])
    return bars, duplicates, record_size


def bucket_epoch(ts, minutes):
    local = datetime.fromtimestamp(ts, TZ)
    minute_of_day = local.hour * 60 + local.minute
    bucket_minute = (minute_of_day // minutes) * minutes
    naive = datetime.combine(local.date(), time(bucket_minute // 60, bucket_minute % 60))
    # Preserve fold for the repeated hour when daylight-saving time ends.
    bucket_local = naive.replace(tzinfo=TZ, fold=local.fold)
    return int(bucket_local.astimezone(UTC).timestamp())


def aggregate(bars, minutes):
    groups = {}
    for bar in bars:
        key = bucket_epoch(bar["ts"], minutes)
        if key not in groups:
            groups[key] = {
                "ts": key, "open": bar["open"], "high": bar["high"],
                "low": bar["low"], "close": bar["close"],
                "tick_volume": bar["tick_volume"],
                "spread_points": bar["spread_points"],
            }
        else:
            g = groups[key]
            g["high"] = max(g["high"], bar["high"])
            g["low"] = min(g["low"], bar["low"])
            g["close"] = bar["close"]
            g["tick_volume"] += bar["tick_volume"]
            g["spread_points"] = max(g["spread_points"], bar["spread_points"])
    return [groups[k] for k in sorted(groups)]


def write_csv(path, bars, digits):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["timestamp_cairo", "timestamp_utc", "open", "high", "low", "close", "tick_volume", "spread_points"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for b in bars:
            dt_utc = datetime.fromtimestamp(b["ts"], UTC)
            dt_local = dt_utc.astimezone(TZ)
            writer.writerow({
                "timestamp_cairo": dt_local.isoformat(timespec="seconds"),
                "timestamp_utc": dt_utc.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "open": f'{b["open"]:.{digits}f}',
                "high": f'{b["high"]:.{digits}f}',
                "low": f'{b["low"]:.{digits}f}',
                "close": f'{b["close"]:.{digits}f}',
                "tick_volume": b["tick_volume"],
                "spread_points": b["spread_points"],
            })


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    metadata = load_metadata()
    manifest = {
        "source": "ForexSB Historical Forex Data / DukasCopy compiled bars",
        "source_url": "https://forexsb.com/historical-forex-data",
        "timezone": "Africa/Cairo",
        "start_local_inclusive": START_LOCAL.isoformat(),
        "end_local_inclusive": "2026-12-04",
        "end_local_exclusive": END_LOCAL_EXCLUSIVE.isoformat(),
        "base_timeframe": "M1",
        "derived_timeframes": ["M5", "M15", "M30", "H1", "H4"],
        "aggregation": "OHLC from M1; tick_volume summed; spread_points max within each bar",
        "symbols_requested": SYMBOLS,
        "symbols": {},
        "notes": [
            "M1 is downloaded from ForexSB; all other listed timeframes are resampled from M1.",
            "Timestamps include the Africa/Cairo UTC offset and a separate UTC timestamp.",
            "No missing minutes are fabricated. Market closures and source gaps remain gaps.",
            "Tick volume is quote/tick activity, not centralized exchange volume.",
            "Data source prices may differ from a broker's executable prices and spreads."
        ],
    }

    def download_symbol(symbol):
        if symbol not in metadata:
            return symbol, None, f"No ForexSB metadata for {symbol}"
        raw = gzip.decompress(get_bytes(f"{BASE_URL}/{symbol}1.lb.gz"))
        return symbol, raw, None

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(download_symbol, s) for s in SYMBOLS]
        downloaded = {}
        errors = {}
        for future in as_completed(futures):
            symbol, raw, error = future.result()
            if error:
                errors[symbol] = error
            else:
                downloaded[symbol] = raw

    for symbol in SYMBOLS:
        if symbol not in downloaded:
            manifest["symbols"][symbol] = {"status": "failed", "error": errors.get(symbol, "Download failed")}
            continue
        meta = metadata[symbol]
        bars, duplicates, record_size = parse_m1(downloaded[symbol], meta)
        if not bars:
            manifest["symbols"][symbol] = {"status": "failed", "error": "No bars in requested date range"}
            continue

        symbol_dir = DATA_DIR / symbol
        outputs = {}
        for timeframe, minutes in PERIODS.items():
            tf_bars = bars if minutes == 1 else aggregate(bars, minutes)
            output_path = symbol_dir / f"{symbol}_{timeframe}.csv"
            write_csv(output_path, tf_bars, int(meta["digits"]))
            outputs[timeframe] = {
                "file": str(output_path.relative_to(ROOT)).replace("\\", "/"),
                "bars": len(tf_bars),
            }

        first = datetime.fromtimestamp(bars[0]["ts"], TZ).isoformat()
        last = datetime.fromtimestamp(bars[-1]["ts"], TZ).isoformat()
        manifest["symbols"][symbol] = {
            "status": "ok",
            "digits": int(meta["digits"]),
            "binary_record_bytes": record_size,
            "duplicate_m1_rows_removed": duplicates,
            "first_bar_cairo": first,
            "last_bar_cairo": last,
            "m1_rows": len(bars),
            "requested_start_reached": bars[0]["ts"] <= int(START_LOCAL.astimezone(UTC).timestamp()),
            "requested_end_reached": bars[-1]["ts"] >= int((END_LOCAL_EXCLUSIVE - timedelta(minutes=1)).astimezone(UTC).timestamp()),
            "files": outputs,
        }
        print(f"{symbol}: {len(bars):,} M1 bars; wrote {len(outputs)} timeframe files")

    manifest_path = ROOT / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    failed = [s for s, v in manifest["symbols"].items() if v["status"] != "ok"]
    if failed:
        raise SystemExit("Collection incomplete for: " + ", ".join(failed))
    print(f"Completed all {len(SYMBOLS)} symbols. Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
