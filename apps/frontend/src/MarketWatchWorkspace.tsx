import { useEffect, useMemo, useState } from "react";

type Quote = { timestamp: string; received_at?: string | null; last_price: string; open?: string | null; high?: string | null; low?: string | null; close?: string | null };
type IndexQuote = { instrument_id: string; symbol: string; display_name: string; exchange: string; quote: Quote | null };
type QuoteResponse = { feed_status: string; quotes: IndexQuote[] };
type Candle = { timestamp: string; close: string };
type HistoryResponse = { candles: Candle[]; available_history_start?: string; available_history_end?: string };
type RangeKey = "1D" | "1W" | "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "ALL";
const ranges: RangeKey[] = ["1D", "1W", "1M", "3M", "6M", "1Y", "3Y", "5Y", "ALL"];
const fmt = (value: string | number | null | undefined) => value == null || value === "" || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const istDate = (date: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
const startDate = (range: RangeKey, now: Date) => {
  if (range === "ALL") return "1990-07-03";
  const d = new Date(now);
  if (range === "1D" || range === "1W") d.setDate(d.getDate() - 7);
  else {
    const months: Record<string, number> = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "3Y": 36, "5Y": 60 };
    d.setMonth(d.getMonth() - months[range]);
  }
  return istDate(d);
};
const toIso = (date: string, end = false) => new Date(date + (end ? "T23:59:59" : "T00:00:00") + "+05:30").toISOString();

async function json<T>(url: string): Promise<T> {
  const response = await fetch(url);
  const body = await response.text();
  if (!response.ok) throw new Error(body || `HTTP ${response.status}`);
  return JSON.parse(body) as T;
}

function Sparkline({ candles }: { candles: Candle[] }) {
  const points = useMemo(() => {
    const values = candles.map(c => Number(c.close)).filter(Number.isFinite);
    if (values.length < 2) return "";
    const min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
    return values.map((value, i) => `${(i / (values.length - 1)) * 100},${36 - ((value - min) / span) * 32}`).join(" ");
  }, [candles]);
  if (!points) return <div className="market-spark-empty">Historical chart data unavailable for this range.</div>;
  const first = Number(candles[0].close), last = Number(candles[candles.length - 1].close);
  return <svg className="market-sparkline" viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="Historical index price trend"><polyline points={points} fill="none" stroke={last >= first ? "#39c99a" : "#ff737d"} strokeWidth="1.8" vectorEffect="non-scaling-stroke" /></svg>;
}

export default function MarketWatchWorkspace({ onOpenTerminal }: { onOpenTerminal: (instrumentId: string) => void }) {
  const [quotes, setQuotes] = useState<QuoteResponse | null>(null);
  const [range, setRange] = useState<RangeKey>("1D");
  const [history, setHistory] = useState<Record<string, Candle[]>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [updated, setUpdated] = useState<Date | null>(null);

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      try { const data = await json<QuoteResponse>("/api/v1/market-data/quotes"); if (active) setQuotes(data); }
      catch { /* quote status is shown as unavailable rather than fabricated */ }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    let active = true;
    const load = async () => {
      if (!quotes?.quotes.length) return;
      setLoading(true); setErrors({});
      const now = new Date();
      const from = startDate(range, now), to = istDate(now);
      const interval = range === "1D" || range === "1W" ? "5m" : "1d";
      const entries = await Promise.all(quotes.quotes.map(async item => {
        try {
          const params = new URLSearchParams({ instrument_id: item.instrument_id, interval, start: toIso(from), end: toIso(to, true) });
          const result = await json<HistoryResponse>("/api/v1/market-data/history?" + params.toString());
          let candles = [...result.candles].sort((a, b) => a.timestamp.localeCompare(b.timestamp));
          if (range === "1D" && candles.length) {
            const last = candles[candles.length - 1].timestamp;
            const day = istDate(new Date(last));
            candles = candles.filter(c => istDate(new Date(c.timestamp)) === day);
          }
          return [item.instrument_id, candles] as const;
        } catch (error) {
          return [item.instrument_id, null, error instanceof Error ? error.message : "History unavailable"] as const;
        }
      }));
      if (!active) return;
      const next: Record<string, Candle[]> = {}, nextErrors: Record<string, string> = {};
      entries.forEach(([id, candles, error]) => { if (candles) next[id] = candles; else nextErrors[id] = error ?? "History unavailable"; });
      setHistory(next); setErrors(nextErrors); setUpdated(new Date()); setLoading(false);
    };
    void load();
    return () => { active = false; };
  }, [quotes?.quotes.map(q => q.instrument_id).join("|"), range]);

  return <section className="market-watch-workspace">
    <div className="index-workspace-heading"><div><span className="eyebrow">NSE · LIVE INDEX WATCH</span><h2>Market Watch</h2><p className="muted small">Choose a historical date range. Open an index to launch its full trading terminal.</p></div><span className={quotes?.feed_status === "CONNECTED" ? "feed-state connected" : "feed-state"}><i />{quotes?.feed_status?.replace(/_/g, " ") ?? "WAITING FOR FEED"}</span></div>
    <div className="market-range-toolbar"><span>DATE RANGE</span>{ranges.map(value => <button key={value} className={range === value ? "chart-chip active" : "chart-chip"} onClick={() => setRange(value)}>{value}</button>)}<small>{loading ? "Loading Dhan history…" : updated ? "Updated " + updated.toLocaleTimeString("en-IN") : "Waiting for historical data"}</small></div>
    <div className="market-watch-grid">{(quotes?.quotes ?? []).map(item => {
      const candles = history[item.instrument_id] ?? [];
      const quote = item.quote;
      const live = quotes?.feed_status === "CONNECTED" && quote?.received_at && Date.now() - new Date(quote.received_at).getTime() <= 5000;
      const last = candles[candles.length - 1];
      const price = quote?.last_price ?? last?.close;
      const first = candles[0] ? Number(candles[0].close) : NaN;
      const change = candles.length > 1 ? Number(last.close) - first : null;
      const pct = change !== null && first ? change / first * 100 : null;
      return <button type="button" className="terminal-panel market-watch-card" key={item.instrument_id} onClick={() => onOpenTerminal(item.instrument_id)}>
        <div className="market-watch-card-head"><div><span className="eyebrow">{item.exchange} INDEX</span><h3>{item.display_name || item.symbol}</h3></div><span className={live ? "quote-state live" : "quote-state"}><i />{live ? "LIVE" : quote ? "STALE" : "HISTORICAL"}</span></div>
        <div className="market-watch-price">{price != null ? "₹" + fmt(price) : "—"}</div>
        <div className={change !== null && change >= 0 ? "live-change up" : "live-change down"}>{change === null ? "Range change unavailable" : `${change >= 0 ? "+" : ""}${fmt(change)} (${pct! >= 0 ? "+" : ""}${fmt(pct!)}%)`}</div>
        <Sparkline candles={candles} />
        <div className="market-watch-card-foot"><span>{candles.length.toLocaleString("en-IN")} historical bars · {range}</span><strong>OPEN TERMINAL ↗</strong></div>
        {errors[item.instrument_id] && <span className="market-watch-error">{errors[item.instrument_id]}</span>}
      </button>;
    })}{!quotes?.quotes.length && <div className="terminal-panel market-watch-empty">Waiting for configured NIFTY and BANKNIFTY quotes. Historical data will be shown when the verified Dhan index mappings are available.</div>}</div>
    <p className="footnote">Market Watch shows a fixed overview chart resolution selected automatically for the date range; it does not expose candle timeframe controls. All prices and chart points come from the Dhan historical API or received live quotes. No sample prices are generated.</p>
  </section>;
}
