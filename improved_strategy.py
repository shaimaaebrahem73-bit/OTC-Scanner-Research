#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
improved_strategy.py - Gate strategy v4 (tuned from measured data).

v3 produced zero signals because two gates were tighter than the
market itself (measured with diagnose.py):
  - gate1 required ADX >= 25 but the median ADX in the data is ~20-25
  - gate2 required distance from EMA20 <= 0.5 ATR but the median is ~0.8-0.94

v4 tunes only these two thresholds, based on the measured quartiles:
  MIN_ADX 25 -> 20
  PROXIMITY_FACTOR 0.5 -> 1.2
Everything else is unchanged. Public interface unchanged:
analyze_entry(pair, df, threshold) still returns a dict or None.
"""

import pandas as pd

SELECTED_PAIRS = ("EURUSD", "USDJPY", "AUDCAD")

MIN_ADX = 20.0          # gate 1: tuned from measured adx distribution
PROXIMITY_FACTOR = 1.2  # gate 2: tuned from measured extension/atr distribution
MIN_EDGE = 1.5          # gate 5: min edge between bull and bear power
SEND_SCORE = 70         # gate 7: single quality threshold (0-100 scale)
WINDOW = 205            # minimum candles for one evaluation


def _indicators(df):
    data = df.copy()
    close = data["close"]
    high = data["high"]
    low = data["low"]

    data["ema20"] = close.ewm(span=20, adjust=False).mean()
    data["ema50"] = close.ewm(span=50, adjust=False).mean()
    data["ema200"] = close.ewm(span=200, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1.0 / 14, adjust=False, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1.0 / 14, adjust=False, min_periods=14).mean()
    rs = gain / loss.replace(0, float("nan"))
    data["rsi"] = (100 - 100 / (1 + rs)).fillna(50)

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    data["macd"] = ema12 - ema26
    data["macd_signal"] = data["macd"].ewm(span=9, adjust=False).mean()
    data["macd_hist"] = data["macd"] - data["macd_signal"]

    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    data["atr"] = tr.ewm(alpha=1.0 / 14, adjust=False, min_periods=14).mean()

    up = high.diff()
    down = -low.diff()
    plus_dm_values = []
    minus_dm_values = []
    for u, d in zip(up, down):
        if u > d and u > 0:
            plus_dm_values.append(u)
        else:
            plus_dm_values.append(0.0)
        if d > u and d > 0:
            minus_dm_values.append(d)
        else:
            minus_dm_values.append(0.0)
    plus_dm = pd.Series(plus_dm_values, index=df.index)
    minus_dm = pd.Series(minus_dm_values, index=df.index)

    atr_w = tr.ewm(alpha=1.0 / 14, adjust=False, min_periods=14).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1.0 / 14, adjust=False, min_periods=14).mean() / atr_w
    minus_di = 100 * minus_dm.ewm(alpha=1.0 / 14, adjust=False, min_periods=14).mean() / atr_w
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, float("nan"))
    data["adx"] = dx.ewm(alpha=1.0 / 14, adjust=False, min_periods=14).mean().fillna(0)

    return data


GATE_NAMES = {
    "not_enough_candles": "not enough candles",
    "pair_not_selected": "pair not selected",
    "weak_trend": "gate1 weak trend",
    "no_aligned_trend": "ema alignment",
    "overextended": "gate2 overextended",
    "no_confirmation": "gate3 no confirmation candle",
    "no_edge": "gate5 no edge",
    "low_score": "gate7 low score",
}


def explain_entry(pair, df, threshold=SEND_SCORE):
    """
    Like analyze_entry but never returns None silently.
    Returns (signal_or_None, rejection_reason_string).
    """
    if df is None or len(df) < WINDOW:
        return None, GATE_NAMES["not_enough_candles"]

    if pair not in SELECTED_PAIRS:
        return None, GATE_NAMES["pair_not_selected"]

    data = _indicators(df)
    last = data.iloc[-1]
    prev = data.iloc[-2]

    if pd.isna(last["atr"]) or last["atr"] <= 0:
        return None, GATE_NAMES["no_aligned_trend"]

    # Gate 1: trend strength
    if last["adx"] < MIN_ADX:
        return None, GATE_NAMES["weak_trend"]
    reasons = ["adx=" + str(round(last["adx"], 1))]

    # Base direction from EMA alignment
    if last["ema50"] > last["ema200"] and last["close"] > last["ema20"]:
        direction = "CALL"
    elif last["ema50"] < last["ema200"] and last["close"] < last["ema20"]:
        direction = "PUT"
    else:
        return None, GATE_NAMES["no_aligned_trend"]
    reasons.append("dir=" + direction)

    # Gate 2: price not overextended from EMA20
    extension = abs(last["close"] - last["ema20"])
    if extension > PROXIMITY_FACTOR * last["atr"]:
        return None, GATE_NAMES["overextended"]
    reasons.append("price_near_ema")

    # Gate 3: confirmation candle body in signal direction
    body = last["close"] - last["open"]
    if direction == "CALL" and body <= 0:
        return None, GATE_NAMES["no_confirmation"]
    if direction == "PUT" and body >= 0:
        return None, GATE_NAMES["no_confirmation"]
    reasons.append("confirm_candle")

    # Gate 5: edge between bull and bear power
    bull_power = (last["rsi"] - 50) / 10.0
    if last["macd_hist"] > 0:
        bull_power += 0.2
    else:
        bull_power -= 0.2
    if last["close"] > last["ema50"]:
        bull_power += 0.2
    else:
        bull_power -= 0.2
    bear_power = -bull_power
    if abs(bull_power - bear_power) < MIN_EDGE:
        return None, GATE_NAMES["no_edge"]
    reasons.append("edge=" + str(round(abs(bull_power - bear_power), 2)))

    # Score on one single 0-100 scale
    score = 50.0
    if direction == "CALL":
        if last["macd_hist"] > prev["macd_hist"]:
            score += 10
        if last["rsi"] > 52:
            score += 8
        if last["close"] > last["ema50"]:
            score += 7
        if last["adx"] > 30:
            score += 5
    else:
        if last["macd_hist"] < prev["macd_hist"]:
            score += 10
        if last["rsi"] < 48:
            score += 8
        if last["close"] < last["ema50"]:
            score += 7
        if last["adx"] > 30:
            score += 5

    # Penalize stretched RSI (exhaustion risk) on the same scale
    rsi_distance = abs(last["rsi"] - 50)
    if rsi_distance > 15:
        score -= (rsi_distance - 15) * 1.0

    # Gate 7: single quality threshold
    if score < threshold:
        return None, GATE_NAMES["low_score"]

    reasons.append("score=" + str(int(round(score))))
    return {
        "direction": direction,
        "score": int(round(score)),
        "reasons": reasons,
    }, ""


def analyze_entry(pair, df, quality_threshold=SEND_SCORE):
    """Same behavior as before: dict or None. Kept for bot.py."""
    signal, _reason = explain_entry(pair, df, quality_threshold)
    return signal
