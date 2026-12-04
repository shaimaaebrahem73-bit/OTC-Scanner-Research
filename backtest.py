#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Backtest for the gate strategy on local XM MT4 CSV files.
Run:  python backtest.py
"""

import csv
from pathlib import Path

import pandas as pd

from improved_strategy import analyze_entry

DATA_PATH = Path(r"C:\Users\I C\AppData\Roaming\MetaQuotes\Terminal\Common\Files")

PAIRS = ("EURUSD", "USDJPY", "AUDCAD")
TIMEFRAME_CODE = "M30"
EXPIRY_MINUTES = 30
WINDOW = 205
MARTINGALE_FACTOR = 2.2
MARTINGALE_PROFIT_SHARE = 0.78
STEP = 3


def load_pair_candles(pair):
    file_path = DATA_PATH / ("XM_" + pair + "_" + TIMEFRAME_CODE + ".csv")
    if not file_path.exists():
        print("File not found: " + str(file_path))
        return None

    df = pd.read_csv(
        file_path,
        header=None,
        names=["datetime", "open", "high", "low", "close", "volume"],
        encoding="utf-8",
    )

    df["datetime"] = pd.to_datetime(
        df["datetime"], format="%Y.%m.%d %H:%M", errors="coerce"
    )
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["datetime", "open", "high", "low", "close"])
    df = df.drop_duplicates(subset="datetime", keep="last")
    df = df.sort_values("datetime").reset_index(drop=True)

    print(pair + ": loaded " + str(len(df)) + " candles")
    return df[["datetime", "open", "high", "low", "close"]]


def settle(direction, entry_price, exit_price):
    if direction == "CALL":
        if exit_price > entry_price:
            return "win"
        if exit_price == entry_price:
            return "tie"
        return "loss"
    if exit_price < entry_price:
        return "win"
    if exit_price == entry_price:
        return "tie"
    return "loss"


def backtest_pair(pair, df, trades_out):
    signals = 0
    wins = 0
    losses = 0
    ties = 0
    mg_attempted = 0
    mg_won = 0
    last_signal_time = None

    for i in range(WINDOW, len(df) - 3, STEP):
        candle_time = df["datetime"].iloc[i]
        if last_signal_time is not None and candle_time <= last_signal_time:
            continue

        window = df.iloc[max(0, i - WINDOW + 1): i + 1]
        signal = analyze_entry(pair, window, 70)
        if signal is None:
            continue

        last_signal_time = candle_time
        signals += 1

        entry_price = float(df["open"].iloc[i + 1])
        expiry_index = min(i + 1 + (EXPIRY_MINUTES // 30), len(df) - 1)
        exit_price = float(df["close"].iloc[expiry_index])
        result = settle(signal["direction"], entry_price, exit_price)

        if result == "win":
            wins += 1
            final = "win_direct"
        elif result == "loss":
            losses += 1
            mg_window = df.iloc[max(0, i + 1 - WINDOW + 1): i + 2]
            mg_signal = analyze_entry(pair, mg_window, 70)
            if mg_signal is not None:
                mg_attempted += 1
                mg_entry = float(df["open"].iloc[min(i + 2, len(df) - 1)])
                mg_expiry = min(i + 2 + (EXPIRY_MINUTES // 30), len(df) - 1)
                mg_result = settle(
                    mg_signal["direction"], mg_entry, float(df["close"].iloc[mg_expiry])
                )
                if mg_result == "win":
                    mg_won += 1
                    final = "win_martingale"
                else:
                    final = "final_loss"
            else:
                final = "final_loss_gates_rejected"
        else:
            ties += 1
            final = "tie"

        trades_out.append({
            "pair": pair,
            "signal_time": str(candle_time),
            "direction": signal["direction"],
            "score": signal["score"],
            "entry": entry_price,
            "exit": exit_price,
            "result": result,
            "final": final,
        })

    stake = 1.0
    profit = wins * stake * MARTINGALE_PROFIT_SHARE
    profit -= losses * stake
    profit += mg_won * (MARTINGALE_FACTOR * stake) * MARTINGALE_PROFIT_SHARE
    mg_lost = mg_attempted - mg_won
    profit -= mg_lost * (stake + MARTINGALE_FACTOR * stake)

    print("")
    print("===== " + pair + " =====")
    print("signals: " + str(signals) + " | direct wins: " + str(wins)
          + " | direct losses: " + str(losses) + " | ties: " + str(ties))
    print("martingale: attempted " + str(mg_attempted) + " | won " + str(mg_won))
    print("net units: " + str(round(profit, 2)))

    return {
        "pair": pair,
        "signals": signals,
        "wins": wins,
        "losses": losses,
        "mg_attempted": mg_attempted,
        "mg_won": mg_won,
        "net_units": profit,
    }


def main():
    all_trades = []
    summary = []
    for pair in PAIRS:
        df = load_pair_candles(pair)
        if df is None or len(df) < WINDOW + 10:
            print(pair + ": not enough data for the test")
            continue
        summary.append(backtest_pair(pair, df, all_trades))

    if all_trades:
        with open("backtest_trades.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=all_trades[0].keys())
            writer.writeheader()
            writer.writerows(all_trades)

    print("")
    print("========== SUMMARY ==========")
    if not summary:
        print("No pair was tested - check that XM files exist")
        return
    total_signals = sum(s["signals"] for s in summary)
    total_wins = sum(s["wins"] + s["mg_won"] for s in summary)
    print("total signals: " + str(total_signals))
    if total_signals > 0:
        percent = round(total_wins / total_signals * 100, 1)
        print("total wins (direct + martingale): " + str(total_wins)
              + " (" + str(percent) + "%)")
    for s in summary:
        print(s["pair"] + ": net " + str(round(s["net_units"], 2)) + " units")
    print("trade details in backtest_trades.csv")


if __name__ == "__main__":
    main()