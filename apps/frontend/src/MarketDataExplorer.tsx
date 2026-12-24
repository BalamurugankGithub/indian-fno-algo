import { useState } from "react";

type Candle = {
  instrument_id: string; interval: string; timestamp: string;
  open: string; high: string; low: string; close: string; volume: number; source: string;
};
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[] };
type Indicator = { timestamp: string; close: string; ema: Record<string, string | null>; rsi: string | null; vwap: string | null; atr: string | null };
type IndicatorResponse = { count: number; candles: Indicator[] };
type BacktestResult = {
  instrument_id: string; interval: string;
  summary: Record<string, string | number | null>;
  trades: Array<{ direction: string; entry_timestamp: string; exit_timestamp: string; entry_price: string; exit_price: string; net_pnl: string; exit_reason: string }>;
  execution_assumptions: Record<string, string>;
};

function localDateTime(daysAgo: number) {
  const date = new Date();
  date.setDate(date.getDate() - daysAgo);
  date.setSeconds(0, 0);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
function number(value: unknown, digits = 2) {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString("en-IN", { maximumFractionDigits: digits }) : String(value);
}
async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* retain response text */ }
    throw new Error(message);
  }
  return body ? JSON.parse(body) as T : {} as T;
}

export default function MarketDataExplorer() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [interval, setInterval] = useState("5m");
  const [start, setStart] = useState(localDateTime(5));
  const [end, setEnd] = useState(localDateTime(0));
  const [candles, setCandles] = useState<Candle[]>([]);
  const [indicators, setIndicators] = useState<Indicator[]>([]);
  const [backtest, setBacktest] = useState<BacktestResult | null>(null);
  const [fastPeriod, setFastPeriod] = useState(9);
  const [slowPeriod, setSlowPeriod] = useState(21);
  const [capital, setCapital] = useState("100000");
  const [loading, setLoading] = useState(false);
  const [backtestLoading, setBacktestLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const instrumentId = `${symbol === "SENSEX" ? "BSE" : "NSE"}:${symbol}:INDEX`;
  const latest = indicators[indicators.length - 1];

  async function loadCandles() {
    setLoading(true); setError(""); setNotice(""); setBacktest(null);
    try {
      const query = new URLSearchParams({
        instrument_id: instrumentId, interval,
        start: new Date(start).toISOString(), end: new Date(end).toISOString(), limit: "5000",
      });
      const result = await api<CandleResponse>(`/api/v1/market-data/candles?${query.toString()}`);
      setCandles(result.candles);
      setIndicators([]);
      if (result.candles.length === 0) {
        setNotice("No stored candles found for this instrument and time range. Import authorized historical data first.");
        return;
      }
      const indicatorResult = await api<IndicatorResponse>("/api/v1/indicators/calculate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instrument_id: instrumentId, interval, candles: result.candles,
          ema_periods: [9, 21, 50], rsi_period: 14, atr_period: 14,
        }),
      });
      setIndicators(indicatorResult.candles);
      setNotice(`Loaded ${result.count} candles. Indicator values are calculated from the selected stored data.`);
    } catch (err) {
      setCandles([]); setIndicators([]);
      setError(err instanceof Error ? err.message : "Unable to load market data.");
    } finally { setLoading(false); }
  }

  async function runBacktest() {
    if (fastPeriod >= slowPeriod) { setError("Fast EMA period must be lower than slow EMA period."); return; }
    if (candles.length < slowPeriod + 1) { setError(`Backtest requires at least ${slowPeriod + 1} candles for the selected slow EMA.`); return; }
    setBacktestLoading(true); setError(""); setNotice("");
    try {
      const result = await api<BacktestResult>("/api/v1/backtests/run", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instrument_id: instrumentId, interval,
          start: new Date(start).toISOString(), end: new Date(end).toISOString(),
          starting_capital: capital,
          strategy: { fast_period: fastPeriod, slow_period: slowPeriod, allow_short: false, quantity: 1 },
          costs: { brokerage_per_order: "20", slippage_bps: "5" },
          candle_limit: 5000,
        }),
      });
      setBacktest(result);
      setNotice("Historical simulation completed. Results are hypothetical and do not represent live execution.");
    } catch (err) { setError(err instanceof Error ? err.message : "Backtest failed."); }
    finally { setBacktestLoading(false); }
  }

  return (
    <section className="panel explorer-panel">
      <div className="panel-heading explorer-heading">
        <div><span className="eyebrow">HISTORICAL DATA WORKSPACE</span><h2>Market data explorer</h2></div>
        <span className="muted tiny">Stored candles · read-only</span>
      </div>
      <div className="explorer-controls">
        <label>Underlying<select value={symbol} onChange={e => setSymbol(e.target.value)}>
          <option value="NIFTY">NIFTY 50</option><option value="BANKNIFTY">BANKNIFTY</option><option value="SENSEX" disabled>SENSEX (future)</option>
        </select></label>
        <label>Interval<select value={interval} onChange={e => setInterval(e.target.value)}>
          {["1m","3m","5m","15m","30m","1h","1d"].map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label>From<input type="datetime-local" value={start} onChange={e => setStart(e.target.value)} /></label>
        <label>To<input type="datetime-local" value={end} onChange={e => setEnd(e.target.value)} /></label>
        <button className="refresh-button explorer-load" onClick={() => void loadCandles()} disabled={loading || !start || !end || new Date(start) >= new Date(end)}>
          {loading ? "Loading…" : "Load candles"}
        </button>
      </div>
      {error && <div className="notice explorer-notice" role="alert">{error}</div>}
      {notice && <p className="explorer-feedback">{notice}</p>}
      <div className="explorer-stats">
        <div><span className="eyebrow">CANDLES LOADED</span><strong>{candles.length.toLocaleString("en-IN")}</strong></div>
        <div><span className="eyebrow">LATEST CLOSE</span><strong>{number(latest?.close ?? candles[candles.length - 1]?.close)}</strong></div>
        <div><span className="eyebrow">EMA 9</span><strong>{number(latest?.ema?.["9"])}</strong></div>
        <div><span className="eyebrow">EMA 21</span><strong>{number(latest?.ema?.["21"])}</strong></div>
        <div><span className="eyebrow">RSI 14</span><strong>{number(latest?.rsi)}</strong></div>
        <div><span className="eyebrow">ATR 14</span><strong>{number(latest?.atr)}</strong></div>
      </div>
      <div className="table-scroll">
        <table className="data-table">
          <thead><tr><th>Time</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th><th>EMA 9</th><th>EMA 21</th><th>RSI</th></tr></thead>
          <tbody>
            {candles.slice(-20).map((candle, index) => {
              const indicator = indicators[indicators.length - Math.min(20, candles.length) + index];
              return <tr key={candle.timestamp}><td>{new Date(candle.timestamp).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
                <td>{number(candle.open)}</td><td>{number(candle.high)}</td><td>{number(candle.low)}</td><td>{number(candle.close)}</td><td>{number(candle.volume, 0)}</td>
                <td>{number(indicator?.ema?.["9"])}</td><td>{number(indicator?.ema?.["21"])}</td><td>{number(indicator?.rsi)}</td></tr>;
            })}
            {candles.length === 0 && <tr><td colSpan={9} className="empty-cell">Load stored candles to inspect price and indicator values.</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="backtest-launch">
        <div><span className="eyebrow">HISTORICAL SIMULATION</span><h3>EMA crossover backtest</h3><p className="muted small">Uses stored candles and the engine's next-bar-open fill assumptions. Long-only in this dashboard.</p></div>
        <div className="backtest-controls">
          <label>Fast EMA<input type="number" min="2" max="500" value={fastPeriod} onChange={e => setFastPeriod(Number(e.target.value))} /></label>
          <label>Slow EMA<input type="number" min="3" max="1000" value={slowPeriod} onChange={e => setSlowPeriod(Number(e.target.value))} /></label>
          <label>Starting capital (₹)<input inputMode="decimal" value={capital} onChange={e => setCapital(e.target.value)} /></label>
          <button className="refresh-button" onClick={() => void runBacktest()} disabled={backtestLoading || candles.length === 0 || !capital || Number(capital) <= 0}>
            {backtestLoading ? "Running…" : "Run backtest"}
          </button>
        </div>
      </div>
      {backtest && <div className="backtest-results">
        <h3>Backtest results <span className="muted tiny">· {backtest.instrument_id} · {backtest.interval}</span></h3>
        <div className="explorer-stats result-stats">
          <div><span className="eyebrow">NET P&amp;L</span><strong className={Number(backtest.summary.net_pnl) >= 0 ? "up" : "down"}>₹{number(backtest.summary.net_pnl)}</strong></div>
          <div><span className="eyebrow">ENDING EQUITY</span><strong>₹{number(backtest.summary.ending_equity)}</strong></div>
          <div><span className="eyebrow">TRADES</span><strong>{number(backtest.summary.trade_count, 0)}</strong></div>
          <div><span className="eyebrow">WIN RATE</span><strong>{number(Number(backtest.summary.win_rate) * 100)}%</strong></div>
          <div><span className="eyebrow">MAX DRAWDOWN</span><strong>{number(Number(backtest.summary.max_drawdown) * 100)}%</strong></div>
          <div><span className="eyebrow">TOTAL COSTS</span><strong>₹{number(backtest.summary.total_costs)}</strong></div>
        </div>
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th>Side</th><th>Entry time</th><th>Exit time</th><th>Entry</th><th>Exit</th><th>Net P&amp;L</th><th>Reason</th></tr></thead>
          <tbody>{backtest.trades.map((trade, index) => <tr key={index}><td>{trade.direction}</td><td>{new Date(trade.entry_timestamp).toLocaleString("en-IN")}</td><td>{new Date(trade.exit_timestamp).toLocaleString("en-IN")}</td><td>{number(trade.entry_price)}</td><td>{number(trade.exit_price)}</td><td className={Number(trade.net_pnl) >= 0 ? "up" : "down"}>{number(trade.net_pnl)}</td><td>{trade.exit_reason.replace(/_/g, " ")}</td></tr>)}
          {backtest.trades.length === 0 && <tr><td colSpan={7} className="empty-cell">No completed trades were generated for this range and strategy.</td></tr>}</tbody>
        </table></div>
        <p className="muted footnote">Assumptions: {backtest.execution_assumptions.fill_timing}; {backtest.execution_assumptions.signal_timing}; stop loss takes precedence if stop and target are both touched in one candle. Historical simulation only, not a forecast.</p>
      </div>}
    </section>
  );
}
