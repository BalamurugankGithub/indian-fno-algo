export type AppTheme = "dark" | "light" | "midnight";
export type IndexQuoteValue = {
  last_price?: string | null;
  close?: string | null;
};
export type DailySessionValue = {
  close: string;
  previousClose: string | null;
};

const istDate = (date: Date) => new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit",
}).format(date);

const isoIst = (date: string, end = false) =>
  new Date(date + (end ? "T23:59:59" : "T00:00:00") + "+05:30").toISOString();

export function isNseMarketSessionOpen(now = new Date()): boolean {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const get = (type: string) => parts.find(part => part.type === type)?.value ?? "";
  const day = get("weekday");
  const minutes = Number(get("hour")) * 60 + Number(get("minute"));
  return ["Mon", "Tue", "Wed", "Thu", "Fri"].includes(day) && minutes >= 555 && minutes < 930;
}

/**
 * Derive the displayed session close from the same genuine 5-minute Dhan
 * candles used by the intraday chart. Dhan's separate daily endpoint can
 * disagree with the final intraday candle; using one source keeps the
 * Market Watch card and chart headline aligned with the plotted session.
 */
export async function loadLastCompletedNiftySession(instrumentId: string, marketOpen: boolean): Promise<DailySessionValue | null> {
  const now = new Date();
  const from = new Date(now);
  from.setDate(from.getDate() - 14);
  const params = new URLSearchParams({
    instrument_id: instrumentId,
    interval: "5m",
    start: isoIst(istDate(from)),
    end: isoIst(istDate(now), true),
  });
  const response = await fetch("/api/v1/market-data/history?" + params.toString());
  if (!response.ok) throw new Error("NIFTY intraday history unavailable (HTTP " + response.status + ")");
  const result = await response.json() as { candles?: Array<{ timestamp: string; close: string }> };
  const todayIst = istDate(now);
  const sorted = (result.candles ?? [])
    .filter(c => Number.isFinite(Number(c.close)) && Number(c.close) > 0)
    .filter(c => Number.isFinite(new Date(c.timestamp).getTime()) && new Date(c.timestamp).getTime() <= now.getTime())
    .filter(c => !marketOpen || istDate(new Date(c.timestamp)) < todayIst)
    .sort((a, b) => a.timestamp.localeCompare(b.timestamp));

  // Keep the final 5-minute close for each trading date, then use the two
  // latest trading dates. This naturally skips weekends and exchange holidays.
  const sessionCloses = new Map<string, string>();
  for (const candle of sorted) sessionCloses.set(istDate(new Date(candle.timestamp)), candle.close);
  const sessions = [...sessionCloses.entries()].sort(([a], [b]) => a.localeCompare(b));
  if (!sessions.length) return null;
  return {
    close: sessions[sessions.length - 1][1],
    previousClose: sessions.length > 1 ? sessions[sessions.length - 2][1] : null,
  };
}

export function calculateNiftyHeadline(
  quote: IndexQuoteValue | null | undefined,
  live: boolean,
  daily: DailySessionValue | null,
) {
  const price = live && quote?.last_price != null
    ? Number(quote.last_price)
    : daily?.close != null ? Number(daily.close) : null;
  const reference = live && quote?.close != null
    ? Number(quote.close)
    : daily?.previousClose != null ? Number(daily.previousClose) : null;
  const validPrice = price !== null && Number.isFinite(price) && price > 0 ? price : null;
  const validReference = reference !== null && Number.isFinite(reference) && reference > 0 ? reference : null;
  const change = validPrice !== null && validReference !== null ? validPrice - validReference : null;
  return {
    price: validPrice,
    reference: validReference,
    change,
    percent: change !== null && validReference !== null ? change / validReference * 100 : null,
  };
}
