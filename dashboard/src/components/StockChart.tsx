import React, { useEffect, useMemo, useRef } from "react";
import { createChart, IChartApi, LineStyle } from "lightweight-charts";
import { formatINR, formatNumber } from "../formatters";
import {
  CandidateCalculations,
  ChartDataPoint,
  ChartRange,
  IndicatorSnapshot,
} from "../types";

interface StockChartProps {
  symbol: string;
  range: ChartRange;
  onRangeChange: (nextRange: ChartRange) => void;
  series: ChartDataPoint[];
  indicators: IndicatorSnapshot | null;
  calculations: CandidateCalculations | null;
}

const RANGES: ChartRange[] = ["1M", "3M", "6M", "1Y"];

export const StockChart: React.FC<StockChartProps> = ({
  symbol,
  range,
  onRangeChange,
  series,
  indicators,
  calculations,
}) => {
  const mainContainerRef = useRef<HTMLDivElement | null>(null);
  const rsiContainerRef = useRef<HTMLDivElement | null>(null);
  const atrContainerRef = useRef<HTMLDivElement | null>(null);

  const orderedSeries = useMemo(() => {
    const byDate = new Map<string, ChartDataPoint>();
    for (const pt of series) {
      byDate.set(pt.date, pt);
    }
    return Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date));
  }, [series]);

  const hasRsi = useMemo(
    () => orderedSeries.some((d) => d.rsi_14 !== null),
    [orderedSeries]
  );
  const hasAtr = useMemo(
    () => orderedSeries.some((d) => d.atr_14 !== null),
    [orderedSeries]
  );

  useEffect(() => {
    if (!mainContainerRef.current || orderedSeries.length === 0) return;

    let mainChart: IChartApi | null = null;
    let rsiChart: IChartApi | null = null;
    let atrChart: IChartApi | null = null;
    let resizeObserver: ResizeObserver | null = null;

    try {
      const commonOptions = {
        layout: {
          background: { color: "#0f172a" },
          textColor: "#cbd5e1",
        },
        grid: {
          vertLines: { color: "#1e293b" },
          horzLines: { color: "#1e293b" },
        },
        rightPriceScale: { borderColor: "#334155" },
        timeScale: { borderColor: "#334155" },
      };

      mainChart = createChart(mainContainerRef.current, {
        ...commonOptions,
        width: mainContainerRef.current.clientWidth || 720,
        height: 340,
      });

      const candleSeries = mainChart.addCandlestickSeries({
        upColor: "#22c55e",
        downColor: "#ef4444",
        borderVisible: false,
        wickUpColor: "#22c55e",
        wickDownColor: "#ef4444",
      });
      candleSeries.setData(
        orderedSeries.map((d) => ({
          time: d.date,
          open: d.open,
          high: d.high,
          low: d.low,
          close: d.close,
        }))
      );

      const volumeSeries = mainChart.addHistogramSeries({
        color: "#38bdf8",
        priceFormat: { type: "volume" },
        priceScaleId: "",
      });
      volumeSeries.priceScale().applyOptions({
        scaleMargins: { top: 0.8, bottom: 0 },
      });
      volumeSeries.setData(
        orderedSeries.map((d) => ({
          time: d.date,
          value: d.volume,
          color: d.close >= d.open ? "rgba(34, 197, 94, 0.35)" : "rgba(239, 68, 68, 0.35)",
        }))
      );

      const ema20Points = orderedSeries
        .filter((d) => d.ema_20 !== null)
        .map((d) => ({ time: d.date, value: d.ema_20 as number }));
      if (ema20Points.length > 0) {
        const ema20Line = mainChart.addLineSeries({
          color: "#f59e0b",
          lineWidth: 2,
          title: "EMA20",
        });
        ema20Line.setData(ema20Points);
      }

      const ema200Points = orderedSeries
        .filter((d) => d.ema_200 !== null)
        .map((d) => ({ time: d.date, value: d.ema_200 as number }));
      if (ema200Points.length > 0) {
        const ema200Line = mainChart.addLineSeries({
          color: "#a855f7",
          lineWidth: 2,
          title: "EMA200",
        });
        ema200Line.setData(ema200Points);
      }

      const vwapPoints = orderedSeries
        .filter((d) => d.rolling_vwap_20 !== null)
        .map((d) => ({ time: d.date, value: d.rolling_vwap_20 as number }));
      if (vwapPoints.length > 0) {
        const vwapLine = mainChart.addLineSeries({
          color: "#38bdf8",
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          title: "VWAP(20)",
        });
        vwapLine.setData(vwapPoints);
      }

      // Support / Resistance price lines
      if (indicators) {
        indicators.support_levels.forEach((lvl, idx) => {
          candleSeries.createPriceLine({
            price: lvl,
            color: "#10b981",
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            title: `S${idx + 1}`,
          });
        });
        indicators.resistance_levels.forEach((lvl, idx) => {
          candleSeries.createPriceLine({
            price: lvl,
            color: "#f97316",
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            title: `R${idx + 1}`,
          });
        });
      }

      // Scenario Entry / Stop / Target lines
      if (calculations) {
        if (calculations.entry_price !== null) {
          candleSeries.createPriceLine({
            price: calculations.entry_price,
            color: "#3b82f6",
            lineWidth: 2,
            lineStyle: LineStyle.Solid,
            title: "Entry",
          });
        }
        if (calculations.stop_price !== null) {
          candleSeries.createPriceLine({
            price: calculations.stop_price,
            color: "#ef4444",
            lineWidth: 2,
            lineStyle: LineStyle.Dashed,
            title: "Stop",
          });
        }
        if (calculations.target_price !== null) {
          candleSeries.createPriceLine({
            price: calculations.target_price,
            color: "#22c55e",
            lineWidth: 2,
            lineStyle: LineStyle.Dashed,
            title: "Target",
          });
        }
      }

      mainChart.timeScale().fitContent();

      if (rsiContainerRef.current) {
        const rsiData = orderedSeries
          .filter((d) => d.rsi_14 !== null)
          .map((d) => ({ time: d.date, value: d.rsi_14 as number }));
        if (rsiData.length > 0) {
          rsiChart = createChart(rsiContainerRef.current, {
            ...commonOptions,
            width: rsiContainerRef.current.clientWidth || 720,
            height: 120,
          });
          const rsiLine = rsiChart.addLineSeries({
            color: "#38bdf8",
            lineWidth: 2,
            title: "RSI(14)",
          });
          rsiLine.setData(rsiData);
          rsiChart.timeScale().fitContent();
        }
      }

      if (atrContainerRef.current) {
        const atrData = orderedSeries
          .filter((d) => d.atr_14 !== null)
          .map((d) => ({ time: d.date, value: d.atr_14 as number }));
        if (atrData.length > 0) {
          atrChart = createChart(atrContainerRef.current, {
            ...commonOptions,
            width: atrContainerRef.current.clientWidth || 720,
            height: 120,
          });
          const atrLine = atrChart.addLineSeries({
            color: "#fbbf24",
            lineWidth: 2,
            title: "ATR(14)",
          });
          atrLine.setData(atrData);
          atrChart.timeScale().fitContent();
        }
      }

      if (typeof ResizeObserver !== "undefined") {
        resizeObserver = new ResizeObserver(() => {
          if (mainChart && mainContainerRef.current && mainContainerRef.current.clientWidth > 0) {
            mainChart.applyOptions({ width: mainContainerRef.current.clientWidth });
          }
          if (rsiChart && rsiContainerRef.current && rsiContainerRef.current.clientWidth > 0) {
            rsiChart.applyOptions({ width: rsiContainerRef.current.clientWidth });
          }
          if (atrChart && atrContainerRef.current && atrContainerRef.current.clientWidth > 0) {
            atrChart.applyOptions({ width: atrContainerRef.current.clientWidth });
          }
        });
        resizeObserver.observe(mainContainerRef.current);
        if (rsiContainerRef.current) resizeObserver.observe(rsiContainerRef.current);
        if (atrContainerRef.current) resizeObserver.observe(atrContainerRef.current);
      }
    } catch {
      // Graceful fallback in headless test environments without canvas support
    }

    return () => {
      resizeObserver?.disconnect();
      mainChart?.remove();
      rsiChart?.remove();
      atrChart?.remove();
    };
  }, [orderedSeries, indicators, calculations]);

  return (
    <section className="panel" aria-label={`Price and indicator chart for ${symbol}`}>
      <div className="panel-header">
        <div>
          <h3>{symbol} Saved Price &amp; Technical Chart</h3>
          <p className="muted-text">
            OHLC candlesticks, volume, EMA20, EMA200, rolling 20-session VWAP, support/resistance, and scenario levels
          </p>
        </div>
        <div className="range-buttons" role="group" aria-label="Chart range">
          {RANGES.map((r) => (
            <button
              key={r}
              type="button"
              className={`chip-btn ${range === r ? "active" : ""}`}
              onClick={() => onRangeChange(r)}
              aria-pressed={range === r}
            >
              {r}
            </button>
          ))}
        </div>
      </div>

      {orderedSeries.length === 0 ? (
        <div className="empty-state">No saved chart bars available for {symbol}.</div>
      ) : (
        <>
          <div ref={mainContainerRef} className="chart-box" data-testid="main-chart-container" />
          <div className="subcharts-grid">
            <div>
              <div className="subchart-label">RSI(14) Wilder</div>
              {hasRsi ? (
                <div ref={rsiContainerRef} className="chart-box-sm" />
              ) : (
                <div className="muted-text small">Insufficient bars for RSI(14).</div>
              )}
            </div>
            <div>
              <div className="subchart-label">ATR(14) Wilder</div>
              {hasAtr ? (
                <div ref={atrContainerRef} className="chart-box-sm" />
              ) : (
                <div className="muted-text small">Insufficient bars for ATR(14).</div>
              )}
            </div>
          </div>
        </>
      )}

      <div className="table-scroll">
        <table className="compact-table" aria-label="Accessible chart indicator summary">
          <thead>
            <tr>
              <th>Latest Close</th>
              <th>EMA20</th>
              <th>EMA200</th>
              <th>Rolling VWAP(20)</th>
              <th>RSI(14)</th>
              <th>ATR(14)</th>
              <th>Support</th>
              <th>Resistance</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{formatINR(indicators?.latest_close)}</td>
              <td>{formatINR(indicators?.ema_20)}</td>
              <td>{formatINR(indicators?.ema_200)}</td>
              <td>{formatINR(indicators?.rolling_vwap_20)}</td>
              <td>{formatNumber(indicators?.rsi_14)}</td>
              <td>{formatINR(indicators?.atr_14)}</td>
              <td>
                {indicators && indicators.support_levels.length > 0
                  ? indicators.support_levels.map((v) => formatINR(v)).join(", ")
                  : "N/A"}
              </td>
              <td>
                {indicators && indicators.resistance_levels.length > 0
                  ? indicators.resistance_levels.map((v) => formatINR(v)).join(", ")
                  : "N/A"}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
};
