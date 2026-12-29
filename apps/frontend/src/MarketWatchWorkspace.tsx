import { useCallback, useEffect, useState } from "react";
import { calculateNiftyHeadline, isNseMarketSessionOpen, loadLastCompletedNiftySession, type DailySessionValue } from "./marketHeadline";

type Quote = { timestamp: string; received_at?: string | null; last_price: string; open?: string | null; high?: string | null; low?: string | null; close?: string | null };
type IndexQuote = { instrument_id: string; symbol: string; display_name: string; exchange: string; quote: Quote | null };
type QuoteResponse = { feed_status: string; market_data_status?: string; subscription_mode?: string; accepted_ticks?: number; last_accepted_tick_at?: string | null; quotes: IndexQuote[] };

const price = (value: string | number | null | undefined) => value == null || value === "" || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function isNifty(item: IndexQuote) {
  const symbol = item.symbol.toUpperCase().replace(/[^A-Z]/g, "");
  return symbol === "NIFTY" || item.instrument_id.toUpperCase() === "NSE:NIFTY:INDEX";
}

export default function MarketWatchWorkspace({ onOpenChart }: { onOpenChart: (instrumentId: string) => void }) {
  const [data, setData] = useState<QuoteResponse | null>(null);
  const [error, setError] = useState("");
  const [updated, setUpdated] = useState<Date | null>(null);
  const [now, setNow] = useState(Date.now());
  const [dailySession, setDailySession] = useState<DailySessionValue | null>(null);
  const [historyError, setHistoryError] = useState("");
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
  const sessionOpen = isNseMarketSessionOpen(new Date(now));
  // A fresh last tick is not a live market price after the NSE session closes.
  // Match the chart workspace: outside 09:15–15:30 IST, show the verified
  // completed-session close from Dhan history instead of the cached LTP.
  const live = sessionOpen && (data?.market_data_status === "RECEIVING" || (!data?.market_data_status && data?.feed_status === "CONNECTED")) && age !== null && age <= 5000;
  const feedLabel = data?.market_data_status ?? (live ? "RECEIVING" : data?.feed_status ?? "DISCONNECTED");

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const result = await loadLastCompletedNiftySession(item?.instrument_id ?? "NSE:NIFTY:INDEX", sessionOpen);
        if (active) { setDailySession(result); setHistoryError(""); }
      } catch (e) {
        if (active) { setDailySession(null); setHistoryError(e instanceof Error ? e.message : "Daily history unavailable"); }
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 60000);
    return () => { active = false; window.clearInterval(timer); };
  }, [item?.instrument_id, sessionOpen]);

  const headline = calculateNiftyHeadline(quote, live, dailySession);
  const label = live ? "LIVE MARKET · RECEIVING" : sessionOpen ? `MARKET OPEN · ${feedLabel.replace(/_/g, " ")}` : `MARKET CLOSED · ${feedLabel.replace(/_/g, " ")}`;
  return <section className="market-watch-workspace">
    <div className="index-workspace-heading"><div><span className="eyebrow">NSE · INDEX MARKET WATCH</span><h2>Market Watch</h2><p className="muted small">NIFTY 50 live value during market hours, or the latest completed trading-session close.</p></div><span className={live ? "feed-state connected" : "feed-state"}><i />{label}</span></div>
    {error && <div className="notice" role="alert">{error}</div>}
    <button type="button" className="terminal-panel nifty-market-card" onClick={() => onOpenChart(item?.instrument_id ?? "NSE:NIFTY:INDEX")}>
      <div className="nifty-market-card-top"><div><span className="eyebrow">NSE · NIFTY 50</span><h3>{item?.display_name ?? "NIFTY 50"}</h3></div><span className={live ? "quote-state live" : "quote-state"}><i />{live ? "LIVE" : feedLabel.replace(/_/g, " ")}</span></div>
      <div className="nifty-market-value">{headline.price !== null ? "₹" + price(headline.price) : "—"}</div>
      <div className={headline.change !== null && headline.change >= 0 ? "live-change up" : "live-change down"}>{headline.change === null ? "Change unavailable" : `${headline.change >= 0 ? "+" : ""}₹${price(headline.change)}  (${headline.percent! >= 0 ? "+" : ""}${price(headline.percent!)}%)`}</div>
      <div className="nifty-market-card-bottom"><span>{live ? "Live Dhan quote · updating automatically" : dailySession ? "Latest completed session close · change vs previous session" : historyError || "Waiting for verified Dhan daily history"}</span><strong>OPEN NIFTY CHART ↗</strong></div>
      {!item && <p className="market-watch-error">NIFTY 50 quote is not present in the enabled index feed. Verify the Dhan NIFTY mapping and feed connection.</p>}
    </button>
    <p className="footnote">Market Watch and the chart use the same NIFTY headline calculation: live LTP versus Dhan's previous close while a fresh live tick is available; otherwise the latest completed daily close versus the preceding trading session. No sample prices are used.</p>
    <div className="market-watch-updated">Last API refresh: {updated?.toLocaleTimeString("en-IN") ?? "Waiting"} · Dhan {data?.subscription_mode ?? "feed"} · {data?.accepted_ticks?.toLocaleString("en-IN") ?? "—"} accepted ticks · Auto refresh every 2 seconds</div>
  </section>;
}
