import { useState } from "react";
import StrategyPaperCandidate from "./StrategyPaperCandidate";

type Candle = {
  instrument_id: string; interval: string; timestamp: string;
  open: string; high: string; low: string; close: string; volume: number; source: string;
};
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[] };
type Signal = {
  signal_timestamp: string; earliest_execution_timestamp: string | null;
  action: "ENTER_LONG" | "EXIT_LONG" | "HOLD"; reason: string;
  fast_ema: string | null; slow_ema: string | null;
  position_after_signal: "LONG" | "FLAT"; execution_status: string;
};
type SignalResponse = {
  strategy: { name: string; version: number; fast_period: number; slow_period: number; direction: string };
  instrument_id: string; interval: string; count: number; signals: Signal[];
  execution_policy: string;
};

function localDateTime(daysAgo: number) {
  const date = new Date();
  date.setDate(date.getDate() - daysAgo);
  date.setSeconds(0, 0);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
function display(value: string | null) {
  if (value === null) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : value;
}
async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* keep response text */ }
    throw new Error(message);
  }
  return body ? JSON.parse(body) as T : {} as T;
}

export default function StrategySignalWorkbench() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [interval, setInterval] = useState("5m");
  const [start, setStart] = useState(localDateTime(5));
  const [end, setEnd] = useState(localDateTime(0));
  const [fastPeriod, setFastPeriod] = useState(9);
  const [slowPeriod, setSlowPeriod] = useState(21);
  const [result, setResult] = useState<SignalResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [selectedCandidate, setSelectedCandidate] = useState<Signal | null>(null);

  const instrumentId = `NSE:${symbol}:INDEX`;
  const events = result?.signals.filter(signal => signal.action !== "HOLD") ?? [];
  const latest = result?.signals[result.signals.length - 1];

  async function generate() {
    if (fastPeriod < 2 || slowPeriod < 3 || fastPeriod >= slowPeriod) {
      setError("Fast EMA must be at least 2 and lower than the slow EMA (minimum 3).");
      return;
    }
    setLoading(true); setError(""); setNotice(""); setResult(null); setSelectedCandidate(null);
    try {
      const query = new URLSearchParams({
        instrument_id: instrumentId, interval,
        start: new Date(start).toISOString(), end: new Date(end).toISOString(), limit: "5000",
      });
      const market = await api<CandleResponse>(`/api/v1/market-data/candles?${query.toString()}`);
      if (market.candles.length < slowPeriod + 1) {
        setNotice(`Only ${market.candles.length} stored candles found. At least ${slowPeriod + 1} are required for these EMA settings.`);
        return;
      }
      const signals = await api<SignalResponse>("/api/v1/strategies/ema-crossover/signals", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instrument_id: instrumentId, interval, candles: market.candles,
          fast_period: fastPeriod, slow_period: slowPeriod,
        }),
      });
      setResult(signals);
      setNotice(`Generated ${signals.count} close-confirmed signal records from ${market.count} stored candles. ${signals.signals.filter(signal => signal.action !== "HOLD").length} actionable event(s) are shown below.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to generate strategy signals.");
    } finally { setLoading(false); }
  }

  return (
    <section className="panel signal-panel">
      <div className="panel-heading signal-heading">
        <div><span className="eyebrow">RULE-BASED STRATEGY RESEARCH</span><h2>Strategy signal workbench</h2></div>
        <span className="muted tiny">Close-confirmed · no order execution</span>
      </div>
      <p className="muted small signal-intro">Generate EMA crossover signals from stored NIFTY or BANKNIFTY index candles. A signal is confirmed only after its candle closes; the earliest eligible execution is the next candle. Index signals are not option prices.</p>
      <div className="signal-controls">
        <label>Underlying<select value={symbol} onChange={e => setSymbol(e.target.value)}><option value="NIFTY">NIFTY 50</option><option value="BANKNIFTY">BANKNIFTY</option></select></label>
        <label>Interval<select value={interval} onChange={e => setInterval(e.target.value)}>{["1m","3m","5m","15m","30m","1h","1d"].map(value => <option key={value}>{value}</option>)}</select></label>
        <label>Fast EMA<input type="number" min="2" max="500" value={fastPeriod} onChange={e => setFastPeriod(Number(e.target.value))} /></label>
        <label>Slow EMA<input type="number" min="3" max="1000" value={slowPeriod} onChange={e => setSlowPeriod(Number(e.target.value))} /></label>
        <label>From<input type="datetime-local" value={start} onChange={e => setStart(e.target.value)} /></label>
        <label>To<input type="datetime-local" value={end} onChange={e => setEnd(e.target.value)} /></label>
        <button className="refresh-button" onClick={() => void generate()} disabled={loading || !start || !end || new Date(start) >= new Date(end)}>{loading ? "Generating…" : "Generate signals"}</button>
      </div>
      {error && <div className="notice paper-error" role="alert">{error}</div>}
      {notice && <p className="explorer-feedback" role="status">{notice}</p>}
      {result && <>
        <div className="signal-summary">
          <div><span className="eyebrow">CANDLES ANALYSED</span><strong>{result.count.toLocaleString("en-IN")}</strong></div>
          <div><span className="eyebrow">ACTIONABLE EVENTS</span><strong>{events.length}</strong></div>
          <div><span className="eyebrow">LATEST STRATEGY STATE</span><strong>{latest?.position_after_signal ?? "—"}</strong></div>
          <div><span className="eyebrow">LATEST SIGNAL</span><strong>{latest?.action ?? "—"}</strong></div>
        </div>
        <div className="table-scroll">
          <table className="data-table signal-table">
            <thead><tr><th>Signal candle time</th><th>Action</th><th>Fast EMA</th><th>Slow EMA</th><th>Earliest execution</th><th>Reason</th><th>Paper candidate</th></tr></thead>
            <tbody>
              {events.slice(-30).reverse().map(signal => <tr key={signal.signal_timestamp}>
                <td>{new Date(signal.signal_timestamp).toLocaleString("en-IN")}</td>
                <td><span className={`signal-action ${signal.action === "ENTER_LONG" ? "enter" : "exit"}`}>{signal.action.replace(/_/g, " ")}</span></td>
                <td>{display(signal.fast_ema)}</td><td>{display(signal.slow_ema)}</td>
                <td>{signal.earliest_execution_timestamp ? new Date(signal.earliest_execution_timestamp).toLocaleString("en-IN") : "No next candle in input"}</td>
                <td>{signal.reason.replace(/_/g, " ")}</td>
                <td>{signal.action === "ENTER_LONG" && signal.earliest_execution_timestamp ? <button className="refresh-button secondary-action" onClick={() => setSelectedCandidate(signal)}>Prepare candidate</button> : "—"}</td>
              </tr>)}
              {events.length === 0 && <tr><td colSpan={7} className="empty-cell">No confirmed EMA crossover events in this data range.</td></tr>}
            </tbody>
          </table>
        </div>
        {selectedCandidate && <StrategyPaperCandidate
          signal={selectedCandidate}
          underlying={symbol}
          interval={interval}
          onQueued={() => setNotice("Paper order queued. Open the Paper Trading Monitor and replay this exact option contract from the signal's next-candle timestamp to simulate its fill.")}
        />}
        <p className="muted footnote">{result.execution_policy} Strategy: EMA {result.strategy.fast_period}/{result.strategy.slow_period}, long-only. A candidate requires an explicitly selected registered option contract, exact next-candle option data, manual approval and paper risk preflight.</p>
      </>}
      <p className="paper-safety"><strong>Safety:</strong> This is an underlying-index signal preview only. No option contract is inferred, no trade is submitted, and live broker execution remains disabled.</p>
    </section>
  );
}
