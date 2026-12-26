import { useCallback, useEffect, useState } from "react";

type Quote = { timestamp: string; received_at?: string | null; last_price: string; open?: string | null; high?: string | null; low?: string | null; close?: string | null };
type IndexQuote = { instrument_id: string; symbol: string; display_name: string; exchange: string; quote: Quote | null };
type QuoteResponse = { feed_status: string; quotes: IndexQuote[] };

const price = (value: string | number | null | undefined) => value == null || value === "" || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function isNifty(item: IndexQuote) {
  const symbol = item.symbol.toUpperCase().replace(/[^A-Z]/g, "");
  return symbol === "NIFTY" || item.instrument_id.toUpperCase() === "NSE:NIFTY:INDEX";
}
function marketSessionNow() {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
  const get = (type: string) => parts.find(part => part.type === type)?.value ?? "";
  const day = get("weekday"), minutes = Number(get("hour")) * 60 + Number(get("minute"));
  return ["Mon", "Tue", "Wed", "Thu", "Fri"].includes(day) && minutes >= 555 && minutes < 930;
}
export default function MarketWatchWorkspace({ onOpenChart }: { onOpenChart: (instrumentId: string) => void }) {
  const [data, setData] = useState<QuoteResponse | null>(null);
  const [error, setError] = useState("");
  const [updated, setUpdated] = useState<Date | null>(null);
  const [now, setNow] = useState(Date.now());
  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/v1/market-data/quotes");
      if (!response.ok) throw new Error("Market quote API returned HTTP " + response.status);
      setData(await response.json() as QuoteResponse); setError(""); setUpdated(new Date());
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to load NIFTY market quote"); }
  }, []);
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => { void refresh(); setNow(Date.now()); }, 2000);
    return () => window.clearInterval(timer);
  }, [refresh]);
  const item = data?.quotes.find(isNifty);
  const quote = item?.quote ?? null;
  const age = quote ? Math.max(0, now - new Date(quote.received_at || quote.timestamp).getTime()) : null;
  const live = data?.feed_status === "CONNECTED" && age !== null && age <= 5000;
  const sessionOpen = marketSessionNow();
  const change = quote?.close && Number(quote.close) > 0 ? Number(quote.last_price) - Number(quote.close) : null;
  const percent = change !== null && quote?.close ? change / Number(quote.close) * 100 : null;
  const label = live ? "LIVE MARKET" : sessionOpen ? "MARKET OPEN · FEED WAITING" : "MARKET CLOSED";
  return <section className="market-watch-workspace">
    <div className="index-workspace-heading"><div><span className="eyebrow">NSE · INDEX MARKET WATCH</span><h2>Market Watch</h2><p className="muted small">NIFTY 50 live value during market hours, or the latest closing value after the session.</p></div><span className={live ? "feed-state connected" : "feed-state"}><i />{label}</span></div>
    {error && <div className="notice" role="alert">{error}</div>}
    <button type="button" className="terminal-panel nifty-market-card" onClick={() => item && onOpenChart(item.instrument_id)} disabled={!item}>
      <div className="nifty-market-card-top"><div><span className="eyebrow">NSE · NIFTY 50</span><h3>{item?.display_name ?? "NIFTY 50"}</h3></div><span className={live ? "quote-state live" : "quote-state"}><i />{live ? "LIVE" : sessionOpen ? "WAITING FOR LIVE TICK" : "LAST CLOSE"}</span></div>
      <div className="nifty-market-value">{quote ? "₹" + price(quote.last_price) : "—"}</div>
      <div className={change !== null && change >= 0 ? "live-change up" : "live-change down"}>{change === null ? "Change unavailable" : `${change >= 0 ? "+" : ""}₹${price(change)}  (${percent! >= 0 ? "+" : ""}${price(percent!)}%)`}</div>
      <div className="nifty-market-card-bottom"><span>{quote ? (live ? "Live quote · updating automatically" : "Most recent received market value") : "Waiting for verified Dhan NIFTY quote"}</span><strong>OPEN NIFTY CHART ↗</strong></div>
      {!item && <p className="market-watch-error">NIFTY 50 quote is not present in the enabled index feed. Verify the Dhan NIFTY mapping and feed connection.</p>}
    </button>
    <p className="footnote">Quotes are read from the Dhan market-data feed. A quote is marked LIVE only when a recent tick is received. Market-session status uses NSE regular weekday trading hours; exchange holidays and exceptional sessions are reflected by the actual tick freshness.</p>
    <div className="market-watch-updated">Last API refresh: {updated?.toLocaleTimeString("en-IN") ?? "Waiting"} · Auto refresh every 2 seconds</div>
  </section>;
}
