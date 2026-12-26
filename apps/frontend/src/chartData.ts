import type { ChartBar } from "./chartTypes";

export type ProviderCandle = {
  timestamp: string;
  open: string | number;
  high: string | number;
  low: string | number;
  close: string | number;
  volume?: number | null;
};

/** Convert provider candles into the provider-neutral, epoch-second chart model. */
export function normalizeChartBars(candles: ProviderCandle[]): ChartBar[] {
  return candles
    .map((candle) => ({
      time: Math.floor(new Date(candle.timestamp).getTime() / 1000),
      timestamp: candle.timestamp,
      open: Number(candle.open),
      high: Number(candle.high),
      low: Number(candle.low),
      close: Number(candle.close),
      ...(candle.volume == null ? {} : { volume: Number(candle.volume) }),
    }))
    .filter((bar) =>
      Number.isFinite(bar.time) &&
      [bar.open, bar.high, bar.low, bar.close].every(Number.isFinite),
    )
    .sort((a, b) => a.time - b.time);
}
