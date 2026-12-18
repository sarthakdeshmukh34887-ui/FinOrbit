"""Market data fetching and validation using yfinance (EOD / delayed, never guaranteed real-time)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol

import pandas as pd
import yfinance as yf

from committee.config import sanitize_secrets
from committee.schemas import (
    MarketDataPacket,
    OHLCVBar,
    OptionalMarketFieldStatus,
    ResolvedSymbol,
)


class MarketDataProvider(Protocol):
    """Protocol for market data providers so offline tests can inject mocks."""

    def fetch_daily_history(self, resolved: ResolvedSymbol, period: str = "2y") -> MarketDataPacket:
        ...


def _normalize_ohlcv_dataframe(df: pd.DataFrame, ticker: str) -> tuple[pd.DataFrame, list[str]]:
    """Normalize yfinance DataFrame: handle MultiIndex, missing columns, duplicates, NaNs, nonpositive prices."""
    warnings: list[str] = []
    if df is None or df.empty:
        return pd.DataFrame(), ["Empty market data response from provider."]

    work = df.copy()
    if isinstance(work.columns, pd.MultiIndex):
        # yfinance may return (Price, Ticker) or (Ticker, Price)
        level0 = [str(c) for c in work.columns.get_level_values(0)]
        level1 = [str(c) for c in work.columns.get_level_values(1)]
        if "Close" in level0 or "Adj Close" in level0:
            work.columns = work.columns.get_level_values(0)
        elif "Close" in level1 or "Adj Close" in level1:
            work.columns = work.columns.get_level_values(1)
        else:
            work.columns = work.columns.get_level_values(0)
        warnings.append(f"Normalized MultiIndex columns for {ticker}.")

    # Deduplicate column names if MultiIndex flattening created duplicates
    if work.columns.duplicated().any():
        work = work.loc[:, ~work.columns.duplicated()]

    required_cols = ["Open", "High", "Low", "Close", "Volume"]
    missing = [col for col in required_cols if col not in work.columns]
    if missing:
        return pd.DataFrame(), [f"Missing required OHLCV columns: {', '.join(missing)}."]

    work = work[required_cols].copy()
    work.index = pd.to_datetime(work.index, errors="coerce")
    work = work[~work.index.isna()]

    if work.index.duplicated().any():
        dup_count = int(work.index.duplicated().sum())
        work = work[~work.index.duplicated(keep="last")]
        warnings.append(f"Removed {dup_count} duplicate timestamp(s).")

    work = work.sort_index()

    for col in required_cols:
        work[col] = pd.to_numeric(work[col], errors="coerce")

    # Never silently forward-fill missing latest price; check latest row before dropping
    if work.empty:
        return pd.DataFrame(), ["No valid dated rows after timestamp parsing."]

    latest_row = work.iloc[-1]
    if pd.isna(latest_row["Close"]) or float(latest_row["Close"]) <= 0:
        return pd.DataFrame(), ["Latest session close is missing or nonpositive (not forward-filled)."]

    invalid_price_mask = (
        work["Open"].isna()
        | work["High"].isna()
        | work["Low"].isna()
        | work["Close"].isna()
        | (work["Open"] <= 0)
        | (work["High"] <= 0)
        | (work["Low"] <= 0)
        | (work["Close"] <= 0)
    )
    dropped = int(invalid_price_mask.sum())
    if dropped > 0:
        work = work[~invalid_price_mask]
        warnings.append(f"Dropped {dropped} session(s) with NaN or nonpositive prices.")

    work["Volume"] = work["Volume"].fillna(0.0).clip(lower=0.0)
    return work, warnings


class YFinanceMarketDataProvider:
    """Yahoo Finance market-data adapter using auto_adjust=True for split/dividend continuity."""

    def fetch_daily_history(self, resolved: ResolvedSymbol, period: str = "2y") -> MarketDataPacket:
        fetched_at = datetime.now(timezone.utc).isoformat()
        optional_fields = {
            "india_vix": OptionalMarketFieldStatus(available=False, note="Unavailable from default yfinance symbol feed"),
            "delivery_pct": OptionalMarketFieldStatus(available=False, note="Unavailable (optional NSE delivery feed not enabled)"),
            "promoter_holding": OptionalMarketFieldStatus(available=False, note="Unavailable (optional promoter feed not enabled)"),
            "intraday_15m": OptionalMarketFieldStatus(available=False, note="Unavailable (daily EOD/delayed workflow)"),
        }
        try:
            df = yf.download(
                tickers=resolved.ticker,
                period=period,
                interval="1d",
                auto_adjust=True,
                progress=False,
                threads=False,
            )
        except Exception as exc:
            return MarketDataPacket(
                symbol=resolved.symbol,
                exchange=resolved.exchange,
                ticker=resolved.ticker,
                source="yfinance",
                auto_adjust=True,
                timeframe="1d",
                fetched_at=fetched_at,
                freshness_status="PROVIDER_ERROR",
                is_delayed_or_eod=True,
                optional_fields=optional_fields,
                error=f"yfinance download failed: {sanitize_secrets(str(exc))}",
                valid=False,
            )

        clean_df, warnings = _normalize_ohlcv_dataframe(df, resolved.ticker)
        if resolved.corporate_action_warning:
            warnings.append(resolved.corporate_action_warning)

        if clean_df.empty:
            return MarketDataPacket(
                symbol=resolved.symbol,
                exchange=resolved.exchange,
                ticker=resolved.ticker,
                source="yfinance",
                auto_adjust=True,
                timeframe="1d",
                fetched_at=fetched_at,
                freshness_status="NO_DATA",
                is_delayed_or_eod=True,
                optional_fields=optional_fields,
                data_warnings=warnings,
                error=warnings[0] if warnings else "No valid market data returned.",
                valid=False,
            )

        bars: list[OHLCVBar] = []
        for idx, row in clean_df.iterrows():
            date_str = idx.strftime("%Y-%m-%d")
            bars.append(
                OHLCVBar(
                    date=date_str,
                    open=round(float(row["Open"]), 4),
                    high=round(float(row["High"]), 4),
                    low=round(float(row["Low"]), 4),
                    close=round(float(row["Close"]), 4),
                    volume=float(row["Volume"]),
                )
            )

        latest_close = bars[-1].close
        prev_close = bars[-2].close if len(bars) >= 2 else None
        price_change_pct = (
            round(((latest_close - prev_close) / prev_close) * 100.0, 2)
            if prev_close and prev_close > 0
            else None
        )

        return MarketDataPacket(
            symbol=resolved.symbol,
            exchange=resolved.exchange,
            ticker=resolved.ticker,
            source="yfinance",
            auto_adjust=True,
            timeframe="1d",
            session_date=bars[-1].date,
            fetched_at=fetched_at,
            freshness_status="EOD_OR_DELAYED",
            is_delayed_or_eod=True,
            session_count=len(bars),
            latest_close=latest_close,
            prev_close=prev_close,
            price_change_pct=price_change_pct,
            volume_latest=bars[-1].volume,
            bars=bars,
            optional_fields=optional_fields,
            data_warnings=warnings,
            valid=True,
        )
