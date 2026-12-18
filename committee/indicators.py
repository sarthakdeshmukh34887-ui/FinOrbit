"""Deterministic technical indicator and support/resistance calculations."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
import pandas as pd

from committee.schemas import ChartDataPoint, IndicatorSnapshot, MarketDataPacket


def _wilder_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Compute RSI using Wilder smoothing (alpha = 1 / period)."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)

    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # Where avg_loss is 0 and avg_gain > 0 -> RSI = 100; where both 0 -> 50
    rsi = rsi.where(avg_loss != 0.0, np.where(avg_gain > 0.0, 100.0, 50.0))
    rsi = rsi.where(avg_gain.notna() & avg_loss.notna(), np.nan)
    return rsi


def _wilder_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Compute ATR using Wilder smoothing (alpha = 1 / period)."""
    prev_close = close.shift(1)
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def _rolling_vwap(close: pd.Series, volume: pd.Series, window: int = 20) -> pd.Series:
    """Rolling 20-session VWAP: sum(close * volume, 20) / sum(volume, 20). Zero volume -> NaN."""
    pv = (close * volume).rolling(window=window, min_periods=window).sum()
    vol_sum = volume.rolling(window=window, min_periods=window).sum()
    return pv / vol_sum.replace(0.0, np.nan)


def _cluster_levels(levels: list[float], tolerance_pct: float = 0.015) -> list[float]:
    if not levels:
        return []
    sorted_lvls = sorted(levels)
    clusters: list[list[float]] = [[sorted_lvls[0]]]
    for lvl in sorted_lvls[1:]:
        if abs(lvl - clusters[-1][-1]) / max(clusters[-1][-1], 1e-9) <= tolerance_pct:
            clusters[-1].append(lvl)
        else:
            clusters.append([lvl])
    return [round(sum(c) / len(c), 2) for c in clusters]


def _compute_support_resistance(
    df: pd.DataFrame,
    latest_close: float,
    recent_sessions: int = 126,
    swing_window: int = 5,
) -> tuple[list[float], list[float]]:
    """Deterministic swing-high / swing-low clustering over recent sessions."""
    recent = df.tail(recent_sessions)
    if len(recent) < swing_window * 2 + 1:
        low_val = round(float(recent["low"].min()), 2)
        high_val = round(float(recent["high"].max()), 2)
        supports = [low_val] if low_val < latest_close else []
        resistances = [high_val] if high_val > latest_close else []
        return supports, resistances

    highs = recent["high"].to_numpy()
    lows = recent["low"].to_numpy()
    swing_highs: list[float] = []
    swing_lows: list[float] = []

    for i in range(swing_window, len(recent) - swing_window):
        window_highs = highs[i - swing_window : i + swing_window + 1]
        window_lows = lows[i - swing_window : i + swing_window + 1]
        if highs[i] == window_highs.max():
            swing_highs.append(float(highs[i]))
        if lows[i] == window_lows.min():
            swing_lows.append(float(lows[i]))

    clustered_supports = [lvl for lvl in _cluster_levels(swing_lows) if lvl < latest_close]
    clustered_resistances = [lvl for lvl in _cluster_levels(swing_highs) if lvl > latest_close]

    # Sort supports descending (nearest first), resistances ascending (nearest first)
    supports = sorted(clustered_supports, reverse=True)[:3]
    resistances = sorted(clustered_resistances)[:3]

    if not supports:
        min_low = round(float(recent["low"].min()), 2)
        if min_low < latest_close:
            supports = [min_low]
    if not resistances:
        max_high = round(float(recent["high"].max()), 2)
        if max_high > latest_close:
            resistances = [max_high]

    return supports, resistances


def _safe_float(val: object, digits: int = 2) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, digits)
    except (TypeError, ValueError):
        return None


def compute_indicators(
    packet: MarketDataPacket,
    recent_sessions: int = 126,
) -> tuple[IndicatorSnapshot, list[ChartDataPoint]]:
    """Compute all deterministic indicators and chart series from a validated MarketDataPacket."""
    if not packet.valid or not packet.bars:
        return IndicatorSnapshot(warnings=["No valid market data bars available."]), []

    df = pd.DataFrame([bar.model_dump() for bar in packet.bars])
    close = df["close"]
    high = df["high"]
    low = df["low"]
    volume = df["volume"]

    rsi_series = _wilder_rsi(close, 14)
    atr_series = _wilder_atr(high, low, close, 14)
    ema20_series = close.ewm(span=20, adjust=False, min_periods=20).mean()
    ema200_available = len(df) >= 200
    ema200_series = (
        close.ewm(span=200, adjust=False, min_periods=200).mean()
        if ema200_available
        else pd.Series(np.nan, index=df.index)
    )
    vwap_series = _rolling_vwap(close, volume, 20)

    latest_close = float(close.iloc[-1])
    rsi_14 = _safe_float(rsi_series.iloc[-1], 2)
    atr_14 = _safe_float(atr_series.iloc[-1], 2)
    ema_20 = _safe_float(ema20_series.iloc[-1], 2)
    ema_200 = _safe_float(ema200_series.iloc[-1], 2) if ema200_available else None
    rolling_vwap_20 = _safe_float(vwap_series.iloc[-1], 2)

    warnings: list[str] = []
    if not ema200_available:
        warnings.append(
            f"EMA200 unavailable: only {len(df)} valid sessions (minimum 200 required)."
        )
    if rolling_vwap_20 is None:
        warnings.append("Rolling 20-session VWAP unavailable (zero volume sum or insufficient sessions).")

    price_vs_ema20_pct = (
        round(((latest_close - ema_20) / ema_20) * 100.0, 2) if ema_20 and ema_20 > 0 else None
    )
    price_vs_ema200_pct = (
        round(((latest_close - ema_200) / ema_200) * 100.0, 2) if ema_200 and ema_200 > 0 else None
    )

    recent_20 = df.tail(20)
    recent_high_20d = _safe_float(recent_20["high"].max(), 2)
    recent_low_20d = _safe_float(recent_20["low"].min(), 2)
    recent_return_20d_pct = (
        round(((latest_close - float(df["close"].iloc[-21])) / float(df["close"].iloc[-21])) * 100.0, 2)
        if len(df) >= 21 and float(df["close"].iloc[-21]) > 0
        else None
    )
    recent_return_126d_pct = (
        round(
            ((latest_close - float(df["close"].iloc[-recent_sessions])) / float(df["close"].iloc[-recent_sessions]))
            * 100.0,
            2,
        )
        if len(df) >= recent_sessions and float(df["close"].iloc[-recent_sessions]) > 0
        else None
    )

    supports, resistances = _compute_support_resistance(df, latest_close, recent_sessions=recent_sessions)

    loc_parts: list[str] = []
    if ema_20 is not None:
        loc_parts.append("above EMA20" if latest_close >= ema_20 else "below EMA20")
    else:
        loc_parts.append("EMA20 unavailable")
    if ema_200 is not None:
        loc_parts.append("above EMA200" if latest_close >= ema_200 else "below EMA200")
    else:
        loc_parts.append("EMA200 unavailable (< 200 sessions)")
    ma_location_summary = "; ".join(loc_parts)

    chart_series: list[ChartDataPoint] = []
    for i in range(len(df)):
        chart_series.append(
            ChartDataPoint(
                date=str(df["date"].iloc[i]),
                open=round(float(df["open"].iloc[i]), 2),
                high=round(float(df["high"].iloc[i]), 2),
                low=round(float(df["low"].iloc[i]), 2),
                close=round(float(df["close"].iloc[i]), 2),
                volume=float(df["volume"].iloc[i]),
                ema_20=_safe_float(ema20_series.iloc[i], 2),
                ema_200=_safe_float(ema200_series.iloc[i], 2),
                rolling_vwap_20=_safe_float(vwap_series.iloc[i], 2),
                rsi_14=_safe_float(rsi_series.iloc[i], 2),
                atr_14=_safe_float(atr_series.iloc[i], 2),
            )
        )

    snapshot = IndicatorSnapshot(
        latest_close=round(latest_close, 2),
        rsi_14=rsi_14,
        atr_14=atr_14,
        ema_20=ema_20,
        ema_200=ema_200,
        ema_200_available=ema200_available,
        rolling_vwap_20=rolling_vwap_20,
        support_levels=supports,
        resistance_levels=resistances,
        price_vs_ema20_pct=price_vs_ema20_pct,
        price_vs_ema200_pct=price_vs_ema200_pct,
        recent_high_20d=recent_high_20d,
        recent_low_20d=recent_low_20d,
        recent_return_20d_pct=recent_return_20d_pct,
        recent_return_126d_pct=recent_return_126d_pct,
        ma_location_summary=ma_location_summary,
        warnings=warnings,
    )
    return snapshot, chart_series
