import type { ChartInstrumentConfig } from "./chartTypes";

export const NIFTY_CHART_CONFIG: ChartInstrumentConfig = {
  instrumentId: "NSE:NIFTY:INDEX",
  symbol: "NIFTY",
  displayName: "NIFTY 50",
  exchange: "NSE",
  priceFormat: { precision: 2, minMove: 0.05, currency: "INR" },
  supportedModes: ["line", "candles"],
  supportedIntervals: ["1m", "3m", "5m", "15m", "25m", "30m", "1h"],
  supportedRanges: ["1D", "1W", "1M", "3M", "6M", "1Y", "3Y", "5Y", "MAX"],
  timezone: "Asia/Kolkata",
};
