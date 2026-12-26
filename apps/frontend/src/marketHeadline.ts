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

export async function loadLastCompletedNiftySession(instrumentId: string, marketOpen: boolean): Promise<DailySessionValue | null> {
  const today = new Date();
  const from = new Date(today);
  from.setDate(from.getDate() - 14);
  const params = new URLSearchParams({
    instrument_id: instrumentId,
    interval: "1d",
    start: isoIst(istDate(from)),
    end: isoIst(istDate(today), true),
  });
  const response = await fetch("/api/v1/market-data/history?" + params.toString());
  if (!response.ok) throw new Error("Daily NIFTY history unavailable (HTTP " + response.status + ")");
  const result = await response.json() as { candles?: Array<{ timestamp: string; close: string }> };
  const todayIst = istDate(today);
  const sorted = (result.candles ?? [])
    .filter(c => Number.isFinite(Number(c.close)) && Number(c.close) > 0)
    .filter(c => !marketOpen || istDate(new Date(c.timestamp)) < todayIst)
    .sort((a, b) => a.timestamp.localeCompare(b.timestamp));
  if (!sorted.length) return null;
  return {
    close: sorted[sorted.length - 1].close,
    previousClose: sorted.length > 1 ? sorted[sorted.length - 2].close : null,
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
