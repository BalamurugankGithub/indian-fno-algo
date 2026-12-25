import { useState } from "react";

type SelectedContract = {
  instrument_id: string;
  trading_symbol: string;
  underlying_symbol: string;
  expiry_date: string;
  strike_price: string;
  option_type: string;
  lot_size: number;
  tick_size: string;
};
type Candle = {
  instrument_id: string; interval: string; timestamp: string;
  open: string; high: string; low: string; close: string; volume: number; source: string;
};
type CandleResponse = { count: number; candles: Candle[] };
type BacktestResponse = {
  contract: { trading_symbol: string; lot_size: number; expiry_date: string };
  strategy: { lots: number; lot_size: number; quantity: number };
  summary: Record<string, string | number | null>;
  trades: Array<{ entry_timestamp: string; exit_timestamp: string; entry_price: string; exit_price: string; net_pnl: string; exit_reason: string; quantity: number }>;
  execution_assumptions: Record<string, string>;
};
type SelectionResponse = {
  selection_method: string;
  underlying: string;
  option_type: string;
  moneyness: string;
  spot_price: string;
  expiry_date: string;
  strike_distance: string;
  strike_distance_pct: string;
  max_distance_pct: string;
  candidate_count: number;
  selected_contract: SelectedContract;
  limitations: string[];
};

function localDateTime(daysAgo: number) {
  const date = new Date();
  date.setDate(date.getDate() - daysAgo);
  date.setSeconds(0, 0);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
function display(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : String(value);
}
function dateTime(value: string) { return new Date(value).toLocaleString("en-IN"); }

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* keep response text */ }
    throw new Error(message);
  }
  return body ? JSON.parse(body) as T : {} as T;
}

export default function OptionContractSelector() {
  const [underlying, setUnderlying] = useState("NIFTY");
  const [optionType, setOptionType] = useState("CE");
  const [spotPrice, setSpotPrice] = useState("");
  const [expiryDate, setExpiryDate] = useState("");
  const [moneyness, setMoneyness] = useState("ATM");
  const [maxDistance, setMaxDistance] = useState("5");
  const [result, setResult] = useState<SelectionResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [backtestError, setBacktestError] = useState("");
  const [backtestLoading, setBacktestLoading] = useState(false);
  const [backtest, setBacktest] = useState<BacktestResponse | null>(null);
  const [interval, setInterval] = useState("5m");
  const [start, setStart] = useState(localDateTime(5));
  const [end, setEnd] = useState(localDateTime(0));
  const [fastPeriod, setFastPeriod] = useState(9);
  const [slowPeriod, setSlowPeriod] = useState(21);
  const [entryRsiMin, setEntryRsiMin] = useState("50");
  const [entryRsiMax, setEntryRsiMax] = useState("70");
  const [exitRsiBelow, setExitRsiBelow] = useState("45");
  const [stopAtr, setStopAtr] = useState("1.5");
  const [targetAtr, setTargetAtr] = useState("2");
  const [capital, setCapital] = useState("100000");
  const [lots, setLots] = useState(1);

  async function selectContract() {
    if (!spotPrice || Number(spotPrice) <= 0) {
      setError("Enter a positive underlying spot price.");
      return;
    }
    setLoading(true); setError(""); setResult(null); setBacktest(null); setBacktestError("");
    try {
      const payload: Record<string, string> = {
        underlying, option_type: optionType, spot_price: spotPrice,
        moneyness, max_distance_pct: maxDistance,
      };
      if (expiryDate) payload.expiry_date = expiryDate;
      const selected = await api<SelectionResponse>("/api/v1/contracts/select-option", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setResult(selected);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to select an option contract.");
    } finally { setLoading(false); }
  }

  async function runDerivativeBacktest() {
    if (!result) return;
    if (fastPeriod < 2 || slowPeriod < 3 || fastPeriod >= slowPeriod) {
      setBacktestError("Fast EMA must be lower than the slow EMA.");
      return;
    }
    if (Number(capital) <= 0 || lots < 1) {
      setBacktestError("Starting capital and lot count must be positive.");
      return;
    }
    setBacktestLoading(true); setBacktestError(""); setBacktest(null);
    try {
      const query = new URLSearchParams({
        instrument_id: result.selected_contract.instrument_id,
        interval,
        start: new Date(start).toISOString(),
        end: new Date(end).toISOString(),
        limit: "5000",
      });
      const market = await api<CandleResponse>(`/api/v1/market-data/candles?${query.toString()}`);
      const minimum = Math.max(slowPeriod + 1, 15);
      if (market.candles.length < minimum) {
        throw new Error(`Only ${market.candles.length} stored option candles found; at least ${minimum} are required. Import authorized historical option data first.`);
      }
      const response = await api<BacktestResponse>("/api/v1/backtests/derivatives/confluence/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          contract_id: result.selected_contract.instrument_id,
          strategy: {
            instrument_id: result.selected_contract.instrument_id,
            interval,
            candles: market.candles,
            fast_period: fastPeriod,
            slow_period: slowPeriod,
            rsi_period: 14,
            atr_period: 14,
            entry_rsi_min: entryRsiMin,
            entry_rsi_max: entryRsiMax,
            exit_rsi_below: exitRsiBelow,
            require_vwap_confirmation: true,
            stop_atr_multiple: stopAtr,
            target_atr_multiple: targetAtr,
          },
          starting_capital: capital,
          lots,
          costs: { brokerage_per_order: "20", slippage_bps: "5" },
        }),
      });
      setBacktest(response);
    } catch (err) {
      setBacktestError(err instanceof Error ? err.message : "Option backtest failed.");
    } finally { setBacktestLoading(false); }
  }

  return (
    <section className="panel option-selector-panel">
      <div className="panel-heading signal-heading">
        <div><span className="eyebrow">CANONICAL DERIVATIVE UNIVERSE</span><h2>Option contract selector</h2></div>
        <span className="muted tiny">Deterministic · no order execution</span>
      </div>
      <p className="muted small signal-intro">Choose a canonical NIFTY or BANKNIFTY option by expiry, moneyness and strike distance. The spot price is entered manually; this tool does not fetch live quotes.</p>
      <div className="option-selector-controls">
        <label>Underlying<select value={underlying} onChange={e => setUnderlying(e.target.value)}><option value="NIFTY">NIFTY 50</option><option value="BANKNIFTY">BANKNIFTY</option></select></label>
        <label>Option side<select value={optionType} onChange={e => setOptionType(e.target.value)}><option value="CE">Call (CE)</option><option value="PE">Put (PE)</option></select></label>
        <label>Spot price<input inputMode="decimal" value={spotPrice} onChange={e => setSpotPrice(e.target.value)} placeholder="Enter underlying spot" /></label>
        <label>Expiry date (optional)<input type="date" value={expiryDate} onChange={e => setExpiryDate(e.target.value)} /></label>
        <label>Moneyness<select value={moneyness} onChange={e => setMoneyness(e.target.value)}><option value="ATM">At the money</option><option value="ITM">In the money</option><option value="OTM">Out of the money</option></select></label>
        <label>Max strike distance (%)<input type="number" min="0.1" max="20" step="0.1" value={maxDistance} onChange={e => setMaxDistance(e.target.value)} /></label>
        <button className="refresh-button" onClick={() => void selectContract()} disabled={loading || !spotPrice}>{loading ? "Selecting…" : "Select option contract"}</button>
      </div>
      {error && <div className="notice paper-error" role="alert">{error}</div>}
      {result && <>
        <div className="option-selected-card">
          <div><span className="eyebrow">SELECTED CANONICAL CONTRACT</span><h3>{result.selected_contract.trading_symbol}</h3><p className="muted tiny">{result.selected_contract.instrument_id}</p></div>
          <div className="option-selected-grid">
            <div><span className="eyebrow">STRIKE</span><strong>{Number(result.selected_contract.strike_price).toLocaleString("en-IN")}</strong></div>
            <div><span className="eyebrow">EXPIRY</span><strong>{result.expiry_date}</strong></div>
            <div><span className="eyebrow">LOT SIZE</span><strong>{result.selected_contract.lot_size}</strong></div>
            <div><span className="eyebrow">DISTANCE</span><strong>{Number(result.strike_distance_pct).toFixed(2)}%</strong></div>
          </div>
          <p className="muted tiny">Method: {result.selection_method.replace(/_/g, " ")} · {result.candidate_count} eligible candidate(s) · Spot used: {Number(result.spot_price).toLocaleString("en-IN")}</p>
        </div>
        <ul className="option-limitations">{result.limitations.map(item => <li key={item}>{item}</li>)}</ul>
      </>}
      {result && <div className="option-backtest">
        <div className="panel-heading"><div><span className="eyebrow">CONTRACT-SPECIFIC HISTORICAL RESEARCH</span><h3>Lot-sized option backtest</h3></div></div>
        <p className="muted small">Uses stored candles for the selected option contract. Quantity is calculated by the backend from lots × canonical lot size.</p>
        <div className="option-backtest-controls">
          <label>Interval<select value={interval} onChange={e => setInterval(e.target.value)}>{["1m","3m","5m","15m","30m","1h","1d"].map(value => <option key={value}>{value}</option>)}</select></label>
          <label>From<input type="datetime-local" value={start} onChange={e => setStart(e.target.value)} /></label>
          <label>To<input type="datetime-local" value={end} onChange={e => setEnd(e.target.value)} /></label>
          <label>Fast EMA<input type="number" min="2" max="500" value={fastPeriod} onChange={e => setFastPeriod(Number(e.target.value))} /></label>
          <label>Slow EMA<input type="number" min="3" max="1000" value={slowPeriod} onChange={e => setSlowPeriod(Number(e.target.value))} /></label>
          <label>Entry RSI min<input type="number" min="0" max="100" value={entryRsiMin} onChange={e => setEntryRsiMin(e.target.value)} /></label>
          <label>Entry RSI max<input type="number" min="0" max="100" value={entryRsiMax} onChange={e => setEntryRsiMax(e.target.value)} /></label>
          <label>Exit RSI below<input type="number" min="0" max="100" value={exitRsiBelow} onChange={e => setExitRsiBelow(e.target.value)} /></label>
          <label>ATR stop multiple<input type="number" min="0.1" max="20" step="0.1" value={stopAtr} onChange={e => setStopAtr(e.target.value)} /></label>
          <label>ATR target multiple<input type="number" min="0.1" max="50" step="0.1" value={targetAtr} onChange={e => setTargetAtr(e.target.value)} /></label>
          <label>Starting capital (₹)<input inputMode="decimal" value={capital} onChange={e => setCapital(e.target.value)} /></label>
          <label>Lots<input type="number" min="1" max="1000" value={lots} onChange={e => setLots(Number(e.target.value))} /></label>
          <button className="refresh-button" onClick={() => void runDerivativeBacktest()} disabled={backtestLoading || !start || !end || new Date(start) >= new Date(end)}>{backtestLoading ? "Backtesting…" : "Run option backtest"}</button>
        </div>
        {backtestError && <div className="notice paper-error" role="alert">{backtestError}</div>}
        {backtest && <>
          <div className="option-selected-grid option-backtest-summary">
            <div><span className="eyebrow">NET P&amp;L</span><strong className={Number(backtest.summary.net_pnl) >= 0 ? "up" : "down"}>₹{display(backtest.summary.net_pnl)}</strong></div>
            <div><span className="eyebrow">ENDING EQUITY</span><strong>₹{display(backtest.summary.ending_equity)}</strong></div>
            <div><span className="eyebrow">TRADES</span><strong>{display(backtest.summary.trade_count)}</strong></div>
            <div><span className="eyebrow">WIN RATE</span><strong>{display(Number(backtest.summary.win_rate) * 100)}%</strong></div>
            <div><span className="eyebrow">MAX DRAWDOWN</span><strong>{display(Number(backtest.summary.max_drawdown) * 100)}%</strong></div>
            <div><span className="eyebrow">QUANTITY</span><strong>{backtest.strategy.quantity}</strong></div>
          </div>
          <div className="table-scroll"><table className="data-table"><thead><tr><th>Entry</th><th>Exit</th><th>Entry price</th><th>Exit price</th><th>Net P&amp;L</th><th>Reason</th></tr></thead>
            <tbody>{backtest.trades.map((trade, index) => <tr key={index}><td>{dateTime(trade.entry_timestamp)}</td><td>{dateTime(trade.exit_timestamp)}</td><td>{display(trade.entry_price)}</td><td>{display(trade.exit_price)}</td><td className={Number(trade.net_pnl) >= 0 ? "up" : "down"}>{display(trade.net_pnl)}</td><td>{trade.exit_reason.replace(/_/g, " ")}</td></tr>)}
            {backtest.trades.length === 0 && <tr><td colSpan={6} className="empty-cell">No completed trades for this option contract and range.</td></tr>}</tbody></table></div>
          <p className="muted footnote">Fill timing: {backtest.execution_assumptions.fill_timing}. Option premium and configured costs are reserved from capital. No expiry settlement is simulated.</p>
        </>}
      </div>}
      <p className="paper-safety"><strong>Safety:</strong> This is a contract filter, not a trading recommendation. It does not assess Greeks, implied volatility, spread, liquidity or live spot freshness.</p>
    </section>
  );
}
