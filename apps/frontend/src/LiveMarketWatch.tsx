import { useCallback, useEffect, useState } from "react";

type Quote = {
  instrument_id: string;
  symbol: string;
  display_name: string;
  exchange: string;
  quote: null | {
    timestamp: string;
    received_at?: string | null;
    last_price: string;
    open?: string | null;
    high?: string | null;
    low?: string | null;
    close?: string | null;
    bid_price?: string | null;
    ask_price?: string | null;
    cumulative_volume?: number | null;
    open_interest?: number | null;
  };
};
type QuoteResponse = {
  provider_id: string;
  feed_status: string;
  connection_count: number;
  accepted_ticks: number;
  last_message_at?: string | null;
  quotes: Quote[];
  live_order_execution: string;
};

function price(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—";
}
function quoteAge(quote: Quote["quote"]) {
  if (!quote) return null;
  const stamp = quote.received_at || quote.timestamp;
  const age = Date.now() - new Date(stamp).getTime();
  return Number.isFinite(age) ? Math.max(0, age) : null;
}

export default function LiveMarketWatch() {
  const [data, setData] = useState<QuoteResponse | null>(null);
  const [error, setError] = useState("");
  const [updated, setUpdated] = useState<Date | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/v1/market-data/quotes");
      if (!response.ok) throw new Error(`Market quote API returned HTTP ${response.status}`);
      const result = await response.json() as QuoteResponse;
      setData(result);
      setError("");
      setUpdated(new Date());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load market quotes");
    } finally { setLoading(false); }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const liveCount = data?.quotes.filter(item => {
    const age = quoteAge(item.quote);
    return data.feed_status === "CONNECTED" && age !== null && age <= 5000;
  }).length ?? 0;

  return <section className="live-market-workspace">
    <div className="live-market-intro">
      <div><span className="eyebrow">DHAN · VERIFIED MARKET TICKS</span><h2>Live index watch</h2><p className="muted small">Underlying prices are sourced from the connected broker feed. This view never substitutes sample or hardcoded prices.</p></div>
      <div className="live-market-actions"><span className={data?.feed_status === "CONNECTED" ? "feed-state connected" : "feed-state"}><i />{data?.feed_status?.replace(/_/g, " ") ?? "CHECKING FEED"}</span><button className="refresh-button" onClick={() => void refresh()} disabled={loading}>Refresh</button></div>
    </div>
    {error && <div className="notice" role="alert">{error}</div>}
    <div className="live-index-grid">
      {(data?.quotes ?? []).map(item => {
        const age = quoteAge(item.quote);
        const isLive = data?.feed_status === "CONNECTED" && age !== null && age <= 5000;
        const q = item.quote;
        const change = q?.close && Number(q.close) > 0 ? Number(q.last_price) - Number(q.close) : null;
        const changePct = change !== null ? change / Number(q?.close) * 100 : null;
        return <article className="terminal-panel live-index-card" key={item.instrument_id}>
          <div className="live-card-heading"><div><span className="eyebrow">{item.exchange} INDEX</span><h3>{item.symbol}</h3><p className="muted small">{item.display_name}</p></div><span className={isLive ? "quote-state live" : "quote-state"}><i />{isLive ? "LIVE" : q ? "STALE" : "NO TICK"}</span></div>
          <div className="live-ltp">{q ? `₹${price(q.last_price)}` : "—"}</div>
          <div className={change !== null && change >= 0 ? "live-change up" : "live-change down"}>{change === null ? "Change unavailable" : `${change >= 0 ? "+" : ""}₹${price(change)} (${changePct! >= 0 ? "+" : ""}${price(changePct!)}%)`}</div>
          <div className="live-ohlc"><div><span>OPEN</span><strong>{price(q?.open)}</strong></div><div><span>HIGH</span><strong>{price(q?.high)}</strong></div><div><span>LOW</span><strong>{price(q?.low)}</strong></div><div><span>PREV. CLOSE</span><strong>{price(q?.close)}</strong></div></div>
          <div className="live-quote-footer"><span>{q ? `Tick ${new Date(q.timestamp).toLocaleTimeString("en-IN")}` : "Waiting for first verified tick"}</span><span>{age === null ? "—" : age < 1000 ? "Just now" : `${Math.floor(age / 1000)}s ago`}</span></div>
        </article>;
      })}
      {!data?.quotes.length && <article className="terminal-panel live-empty">{loading ? "Connecting to market quote service…" : "No enabled underlying instruments are configured."}</article>}
    </div>
    <div className="terminal-panel feed-diagnostics"><div><span className="eyebrow">FEED DIAGNOSTICS</span><h3>Connection health</h3></div><div className="diagnostic-grid"><div><span>Provider</span><strong>{data?.provider_id ?? "—"}</strong></div><div><span>Fresh index quotes</span><strong>{liveCount}</strong></div><div><span>Accepted ticks</span><strong>{data?.accepted_ticks?.toLocaleString("en-IN") ?? "—"}</strong></div><div><span>Connections</span><strong>{data?.connection_count ?? "—"}</strong></div><div><span>Last API refresh</span><strong>{updated?.toLocaleTimeString("en-IN") ?? "—"}</strong></div></div><p className="footnote">A connected socket alone does not guarantee fresh prices. Each index is marked LIVE only when a verified tick is recent. If the market is closed, the last tick may appear as stale.</p></div>
    <div className="safety-panel terminal-panel"><strong>Paper trading safety</strong><p>Market data only. No broker orders are submitted. Live order execution remains disabled.</p></div>
  </section>;
}
