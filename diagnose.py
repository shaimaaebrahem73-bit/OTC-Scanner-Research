#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
diagnose.py - explains why the strategy produces zero signals.

It walks the exact same windows as backtest.py and reports:
1) the rejection reason of every window (via explain_entry)
2) the pass rate of every gate individually
3) indicator statistics (adx, extension, rsi) so we can tune
   the thresholds with real numbers instead of guessing.

Run:  python diagnose.py
"""

from collections import Counter

import pandas as pd

from backtest import PAIRS, STEP, load_pair_candles
from improved_strategy import (
    MIN_ADX,
    MIN_EDGE,
    PROXIMITY_FACTOR,
    WINDOW,
    _indicators,
    explain_entry,
)

THRESHOLD = 70


def bull_power_of(last):
    p = (last["rsi"] - 50) / 10.0
    if last["macd_hist"] > 0:
        p += 0.2
    else:
        p -= 0.2
    if last["close"] > last["ema50"]:
        p += 0.2
    else:
        p -= 0.2
    return p


def stats_line(vals):
    s = pd.Series(vals)
    return (
        "min " + str(round(s.min(), 2))
        + " | p25 " + str(round(s.quantile(0.25), 2))
        + " | med " + str(round(s.median(), 2))
        + " | p75 " + str(round(s.quantile(0.75), 2))
        + " | max " + str(round(s.max(), 2))
    )


def diagnose_pair(pair, df):
    reasons = Counter()
    gate = Counter()
    adx_vals = []
    ext_vals = []
    rsi_vals = []
    score_vals = []
    n = 0

    for i in range(WINDOW, len(df) - 3, STEP):
        window = df.iloc[max(0, i - WINDOW + 1): i + 1]
        signal, reason = explain_entry(pair, window, THRESHOLD)
        if signal is None:
            reasons[reason] += 1
        else:
            reasons["SIGNAL"] += 1
            score_vals.append(signal["score"])

        data = _indicators(window)
        last = data.iloc[-1]
        n += 1

        adx_vals.append(float(last["adx"]))
        ext = abs(last["close"] - last["ema20"]) / float(last["atr"])
        ext_vals.append(ext)
        rsi_vals.append(float(last["rsi"]))

        if last["adx"] >= MIN_ADX:
            gate["1_trend_adx"] += 1

        up = last["ema50"] > last["ema200"] and last["close"] > last["ema20"]
        down = last["ema50"] < last["ema200"] and last["close"] < last["ema20"]
        if up or down:
            gate["2_ema_align"] += 1

        if ext <= PROXIMITY_FACTOR:
            gate["3_proximity"] += 1

        body = last["close"] - last["open"]
        if (up and body > 0) or (down and body < 0):
            gate["4_confirm_candle"] += 1

        bp = bull_power_of(last)
        if abs(bp - (-bp)) >= MIN_EDGE:
            gate["5_edge"] += 1

        if abs(last["rsi"] - 50) <= 15:
            gate["6_rsi_not_stretched"] += 1

    print("")
    print("===== " + pair + " =====")
    print("windows evaluated: " + str(n))
    print("rejection reasons:")
    for reason, cnt in reasons.most_common():
        pct = round(100.0 * cnt / n, 1)
        print("  " + reason + ": " + str(cnt) + " (" + str(pct) + "%)")
    print("individual gate pass rates:")
    for k in sorted(gate):
        pct = round(100.0 * gate[k] / n, 1)
        print("  " + k + ": " + str(gate[k]) + " (" + str(pct) + "%)")
    print("adx distribution (need >= " + str(MIN_ADX) + "): " + stats_line(adx_vals))
    print("extension/atr (need <= " + str(PROXIMITY_FACTOR) + "): " + stats_line(ext_vals))
    print("rsi distribution: " + stats_line(rsi_vals))
    if score_vals:
        print("scores of accepted signals: " + stats_line(score_vals))


def main():
    for pair in PAIRS:
        df = load_pair_candles(pair)
        if df is None or len(df) < WINDOW + 10:
            print(pair + ": not enough data")
            continue
        diagnose_pair(pair, df)
    print("")
    print("Copy this whole output back to the chat.")


if __name__ == "__main__":
    main()
