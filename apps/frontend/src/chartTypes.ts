import type { AppTheme } from "./marketHeadline";

export type ChartMode = "line" | "candles" | "ohlc";
export type ChartRange = "1D" | "1W" | "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "MAX";

export type ChartBar = {
  time: number;
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
};

export type ChartInstrumentConfig = {
  instrumentId: string;
  symbol: string;
  displayName: string;
  exchange: string;
  priceFormat: { precision: number; minMove: number; currency?: string };
  supportedModes: ChartMode[];
  supportedIntervals: string[];
  supportedRanges: ChartRange[];
  timezone: string;
};

export type ChartEngineTheme = AppTheme;
