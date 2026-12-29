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
  // Dhan history can return overlapping batch boundaries. Lightweight Charts
  // requires strictly increasing, unique timestamps; duplicate bars make
  // setData reject the entire series and leave the chart blank.
  const byTimestamp = new Map<number, ChartBar>();
  for (const candle of candles) {
    const time = Math.floor(new Date(candle.timestamp).getTime() / 1000);
    const bar: ChartBar = {
      time,
      timestamp: candle.timestamp,
      open: Number(candle.open),
      high: Number(candle.high),
      low: Number(candle.low),
      close: Number(candle.close),
      ...(candle.volume == null ? {} : { volume: Number(candle.volume) }),
    };
    if (
      Number.isFinite(time) &&
      [bar.open, bar.high, bar.low, bar.close].every(Number.isFinite)
    ) {
      // Keep the last provider occurrence for an overlapping timestamp.
      byTimestamp.set(time, bar);
    }
  }
  return [...byTimestamp.values()].sort((a, b) => a.time - b.time);
}
