import { useState } from "react";

type Candle = {
  instrument_id: string; interval: string; timestamp: string;
  open: string; high: string; low: string; close: string; volume: number; source: string;
};
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[] };
type Signal = {
  signal_timestamp: string; earliest_execution_timestamp: string | null;
  action: "ENTER_LONG" | "EXIT_LONG" | "HOLD"; reason: string;
  fast_ema: string | null; slow_ema: string | null; rsi: string | null;
  vwap: string | null; atr: string | null;
  reference_stop_loss: string | null; reference_target: string | null;
  position_after_signal: string; confirmation_candle_timestamp: string | null;
  confirmation_trend: string | null;
};
type SignalResponse = {
  strategy: { name: string; confirmation_interval: string | null; multi_timeframe_confirmation: boolean };
  count: number; signals: Signal[]; execution_policy: string;
};
type BacktestResponse = {
  summary: Record<string, string | number | null>;
  trades: Array<{ entry_timestamp: string; exit_timestamp: string; entry_price: string; exit_price: string; net_pnl: string; exit_reason: string }>;
  execution_assumptions: Record<string, string>;
};
type WalkForwardResponse = {
  fold_count: number;
  selection_objective: string;
  methodology: { parameter_set_count: number; training_bars: number; testing_bars: number; step_bars: number; selection: string };
  out_of_sample_summary: {
    net_pnl: string; trade_count: number; win_count: number; loss_count: number;
    breakeven_count: number; win_rate: string; average_win: string | null;
    average_loss: string | null; profit_factor: string | null;
    profitable_fold_count: number; profitable_fold_rate: string;
    best_fold_net_pnl: string; worst_fold_net_pnl: string;
    max_fold_drawdown: string; total_costs: string; gross_pnl: string;
    capital_per_fold: string; capital_resets_each_fold: boolean;
  };
  folds: Array<{
    fold: number; training_start: string; training_end: string;
    validation_start: string; validation_end: string;
    selected_parameters: { fast_period: number; slow_period: number; entry_rsi_min: string; entry_rsi_max: string; exit_rsi_below: string; stop_atr_multiple: string; target_atr_multiple: string };
    training_metrics: { net_pnl: string; max_drawdown: string; trade_count: number; selection_score: string };
    validation_metrics: { net_pnl: string; max_drawdown: string; trade_count: number };
    validation_trade_count: number;
  }>;
};

const intervalMinutes: Record<string, number> = {
  "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "1d": 1440,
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

export default function ConfluenceStrategyWorkbench() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [interval, setInterval] = useState("5m");
  const [confirmationEnabled, setConfirmationEnabled] = useState(true);
  const [confirmationInterval, setConfirmationInterval] = useState("15m");
  const [start, setStart] = useState(localDateTime(5));
  const [end, setEnd] = useState(localDateTime(0));
  const [fastPeriod, setFastPeriod] = useState(9);
  const [slowPeriod, setSlowPeriod] = useState(21);
  const [entryRsiMin, setEntryRsiMin] = useState("50");
  const [entryRsiMax, setEntryRsiMax] = useState("70");
  const [exitRsiBelow, setExitRsiBelow] = useState("45");
  const [stopAtr, setStopAtr] = useState("1.5");
  const [targetAtr, setTargetAtr] = useState("2");
  const [requireVwap, setRequireVwap] = useState(true);
  const [capital, setCapital] = useState("100000");
  const [quantity, setQuantity] = useState(1);
  const [result, setResult] = useState<SignalResponse | null>(null);
  const [backtest, setBacktest] = useState<BacktestResponse | null>(null);
  const [walkForward, setWalkForward] = useState<WalkForwardResponse | null>(null);
  const [walkForwardLoading, setWalkForwardLoading] = useState(false);
  const [walkForwardError, setWalkForwardError] = useState("");
  const [trainingBars, setTrainingBars] = useState(250);
  const [testingBars, setTestingBars] = useState(50);
  const [loading, setLoading] = useState(false);
  const [backtestLoading, setBacktestLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const instrumentId = `NSE:${symbol}:INDEX`;
  const events = result?.signals.filter(signal => signal.action !== "HOLD") ?? [];
  const validConfirmations = Object.keys(intervalMinutes).filter(
    value => intervalMinutes[value] > intervalMinutes[interval],
  );

  async function buildStrategyPayload() {
    if (fastPeriod < 2 || slowPeriod < 3 || fastPeriod >= slowPeriod) {
      throw new Error("Fast EMA must be at least 2 and lower than the slow EMA.");
    }
    const query = new URLSearchParams({
      instrument_id: instrumentId, interval,
      start: new Date(start).toISOString(), end: new Date(end).toISOString(), limit: "5000",
    });
    const market = await api<CandleResponse>(`/api/v1/market-data/candles?${query.toString()}`);
    if (market.candles.length < Math.max(slowPeriod + 1, 15)) {
      throw new Error(`Only ${market.candles.length} stored candles found; at least ${Math.max(slowPeriod + 1, 15)} are required.`);
    }
    const strategy: Record<string, unknown> = {
      instrument_id: instrumentId, interval, candles: market.candles,
      fast_period: fastPeriod, slow_period: slowPeriod,
      rsi_period: 14, atr_period: 14,
      entry_rsi_min: entryRsiMin, entry_rsi_max: entryRsiMax,
      exit_rsi_below: exitRsiBelow,
      require_vwap_confirmation: requireVwap,
      stop_atr_multiple: stopAtr, target_atr_multiple: targetAtr,
    };
    if (confirmationEnabled) {
      if (!validConfirmations.includes(confirmationInterval)) {
        throw new Error("Choose a higher timeframe than the strategy interval.");
      }
      const higherQuery = new URLSearchParams({
        instrument_id: instrumentId, interval: confirmationInterval,
        start: new Date(start).toISOString(), end: new Date(end).toISOString(), limit: "5000",
      });
      const higher = await api<CandleResponse>(`/api/v1/market-data/candles?${higherQuery.toString()}`);
      if (higher.candles.length < slowPeriod + 1) {
        throw new Error(`Only ${higher.candles.length} higher-timeframe candles found; at least ${slowPeriod + 1} are required.`);
      }
      strategy.confirmation_interval = confirmationInterval;
      strategy.confirmation_candles = higher.candles;
    }
    return { strategy, candleCount: market.count };
  }

  async function generateSignals() {
    setLoading(true); setError(""); setNotice(""); setResult(null); setBacktest(null); setWalkForward(null);
    try {
      const payload = await buildStrategyPayload();
      const response = await api<SignalResponse>("/api/v1/strategies/confluence/signals", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload.strategy),
      });
      setResult(response);
      setNotice(`Analysed ${payload.candleCount} stored candles and generated ${response.count} close-confirmed signal records.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to generate confluence signals.");
    } finally { setLoading(false); }
  }

  async function runBacktest() {
    if (!capital || Number(capital) <= 0 || quantity < 1) {
      setError("Starting capital and quantity must be positive.");
      return;
    }
    setBacktestLoading(true); setError(""); setNotice(""); setBacktest(null); setWalkForward(null);
    try {
      const payload = await buildStrategyPayload();
      const response = await api<BacktestResponse>("/api/v1/backtests/confluence/run", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          strategy: payload.strategy, starting_capital: capital, quantity,
          costs: { brokerage_per_order: "20", slippage_bps: "5" },
        }),
      });
      setBacktest(response);
      setNotice("Confluence backtest completed with next-candle-open fills and configured transaction costs.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confluence backtest failed.");
    } finally { setBacktestLoading(false); }
  }

  async function runWalkForward() {
    if (trainingBars < 50 || testingBars < 20) {
      setWalkForwardError("Training bars must be at least 50 and validation bars at least 20.");
      return;
    }
    setWalkForwardLoading(true); setWalkForwardError(""); setWalkForward(null); setBacktest(null);
    try {
      const payload = await buildStrategyPayload();
      const candles = (payload.strategy.candles as Candle[]).length;
      if (candles < trainingBars + testingBars) {
        throw new Error(`Walk-forward requires at least ${trainingBars + testingBars} stored candles; found ${candles}.`);
      }
      const baseline = {
        fast_period: fastPeriod, slow_period: slowPeriod,
        entry_rsi_min: entryRsiMin, entry_rsi_max: entryRsiMax,
        exit_rsi_below: exitRsiBelow, stop_atr_multiple: stopAtr,
        target_atr_multiple: targetAtr,
      };
      const fasterFast = Math.max(2, fastPeriod - 2);
      const fasterSlow = Math.max(fasterFast + 1, slowPeriod - 4);
      const slowerFast = Math.min(500, fastPeriod + 2);
      const slowerSlow = Math.max(slowerFast + 1, Math.min(1000, slowPeriod + 4));
      const stricterEntryMin = Math.min(99, Number(entryRsiMin) + 5);
      const stricterEntryMax = Math.max(stricterEntryMin + 1, Number(entryRsiMax));
      const parameterCandidates = [
        baseline,
        { ...baseline, fast_period: fasterFast, slow_period: fasterSlow },
        { ...baseline, fast_period: slowerFast, slow_period: slowerSlow },
        {
          ...baseline,
          entry_rsi_min: String(stricterEntryMin),
          entry_rsi_max: String(Math.min(100, stricterEntryMax)),
          exit_rsi_below: String(Math.min(Number(exitRsiBelow), stricterEntryMin - 1)),
        },
        {
          ...baseline,
          stop_atr_multiple: String(Math.max(0.1, Number(stopAtr) * 0.8)),
          target_atr_multiple: String(Math.min(50, Number(targetAtr) * 1.2)),
        },
      ];
      // Remove duplicates for boundary configurations while retaining the baseline.
      const parameterSets = Array.from(
        new Map(parameterCandidates.map(candidate => [
          JSON.stringify(candidate), candidate,
        ])).values(),
      );
      if (parameterSets.length < 2) {
        throw new Error("Unable to construct two distinct parameter sets; adjust EMA or ATR settings.");
      }
      const response = await api<WalkForwardResponse>("/api/v1/backtests/confluence/walk-forward", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          strategy: payload.strategy,
          training_bars: trainingBars,
          testing_bars: testingBars,
          step_bars: testingBars,
          parameter_sets: parameterSets,
          starting_capital: capital,
          quantity,
          costs: { brokerage_per_order: "20", slippage_bps: "5" },
        }),
      });
      setWalkForward(response);
      setNotice("Walk-forward evaluation completed. Parameters were selected only on each training window.");
    } catch (err) {
      setWalkForwardError(err instanceof Error ? err.message : "Walk-forward evaluation failed.");
    } finally { setWalkForwardLoading(false); }
  }

  return (
    <section className="panel confluence-panel">
      <div className="panel-heading signal-heading">
        <div><span className="eyebrow">MULTI-INDICATOR RESEARCH</span><h2>Confluence strategy workbench</h2></div>
        <span className="muted tiny">Long-only · signal and backtest only</span>
      </div>
      <p className="muted small signal-intro">Combine EMA trend, RSI momentum, optional session VWAP and completed higher-timeframe EMA confirmation. Signals are close-confirmed; backtest fills occur at the next candle open.</p>
      <div className="signal-controls confluence-controls">
        <label>Underlying<select value={symbol} onChange={e => setSymbol(e.target.value)}><option value="NIFTY">NIFTY 50</option><option value="BANKNIFTY">BANKNIFTY</option></select></label>
        <label>Strategy interval<select value={interval} onChange={e => {
          const nextInterval = e.target.value;
          const nextConfirmations = Object.keys(intervalMinutes).filter(value => intervalMinutes[value] > intervalMinutes[nextInterval]);
          setInterval(nextInterval);
          if (nextConfirmations.length === 0) setConfirmationEnabled(false);
          else if (!nextConfirmations.includes(confirmationInterval)) setConfirmationInterval(nextConfirmations[0]);
        }}>{Object.keys(intervalMinutes).map(value => <option key={value}>{value}</option>)}</select></label>
        <label>Fast EMA<input type="number" min="2" max="500" value={fastPeriod} onChange={e => setFastPeriod(Number(e.target.value))} /></label>
        <label>Slow EMA<input type="number" min="3" max="1000" value={slowPeriod} onChange={e => setSlowPeriod(Number(e.target.value))} /></label>
        <label>Entry RSI min<input type="number" min="0" max="100" value={entryRsiMin} onChange={e => setEntryRsiMin(e.target.value)} /></label>
        <label>Entry RSI max<input type="number" min="0" max="100" value={entryRsiMax} onChange={e => setEntryRsiMax(e.target.value)} /></label>
        <label>Exit RSI below<input type="number" min="0" max="100" value={exitRsiBelow} onChange={e => setExitRsiBelow(e.target.value)} /></label>
        <label>ATR stop multiple<input type="number" min="0.1" max="20" step="0.1" value={stopAtr} onChange={e => setStopAtr(e.target.value)} /></label>
        <label>ATR target multiple<input type="number" min="0.1" max="50" step="0.1" value={targetAtr} onChange={e => setTargetAtr(e.target.value)} /></label>
        <label>From<input type="datetime-local" value={start} onChange={e => setStart(e.target.value)} /></label>
        <label>To<input type="datetime-local" value={end} onChange={e => setEnd(e.target.value)} /></label>
        <label className="confluence-check"><input type="checkbox" checked={requireVwap} onChange={e => setRequireVwap(e.target.checked)} /> Require price above session VWAP</label>
        <label className="confluence-check"><input type="checkbox" checked={confirmationEnabled} onChange={e => setConfirmationEnabled(e.target.checked)} /> Enable higher-timeframe confirmation</label>
        <label>Confirmation interval<select value={confirmationInterval} disabled={!confirmationEnabled} onChange={e => setConfirmationInterval(e.target.value)}>{validConfirmations.map(value => <option key={value}>{value}</option>)}</select></label>
      </div>
      <div className="confluence-actions">
        <button className="refresh-button" onClick={() => void generateSignals()} disabled={loading || backtestLoading || !start || !end || new Date(start) >= new Date(end)}>{loading ? "Generating…" : "Generate signals"}</button>
        <label>Starting capital (₹)<input value={capital} onChange={e => setCapital(e.target.value)} inputMode="decimal" /></label>
        <label>Quantity (units)<input type="number" min="1" max="100000" value={quantity} onChange={e => setQuantity(Number(e.target.value))} /></label>
        <button className="refresh-button secondary-action" onClick={() => void runBacktest()} disabled={loading || backtestLoading || !start || !end || new Date(start) >= new Date(end)}>{backtestLoading ? "Backtesting…" : "Run confluence backtest"}</button>
      </div>
      <div className="walk-forward-controls">
        <label>Training bars<input type="number" min="50" max="50000" value={trainingBars} onChange={e => setTrainingBars(Number(e.target.value))} /></label>
        <label>Validation bars<input type="number" min="20" max="10000" value={testingBars} onChange={e => setTestingBars(Number(e.target.value))} /></label>
        <button className="refresh-button secondary-action" onClick={() => void runWalkForward()} disabled={loading || backtestLoading || walkForwardLoading || !start || !end || new Date(start) >= new Date(end)}>{walkForwardLoading ? "Validating…" : "Run walk-forward validation"}</button>
      </div>
      {walkForwardError && <div className="notice paper-error" role="alert">{walkForwardError}</div>}
      {error && <div className="notice paper-error" role="alert">{error}</div>}
      {notice && <p className="explorer-feedback" role="status">{notice}</p>}
      {result && <>
        <div className="signal-summary">
          <div><span className="eyebrow">CANDLES</span><strong>{result.count.toLocaleString("en-IN")}</strong></div>
          <div><span className="eyebrow">ACTIONABLE EVENTS</span><strong>{events.length}</strong></div>
          <div><span className="eyebrow">LATEST STATE</span><strong>{result.signals[result.signals.length - 1]?.position_after_signal ?? "—"}</strong></div>
          <div><span className="eyebrow">MULTI-TIMEFRAME</span><strong>{result.strategy.multi_timeframe_confirmation ? result.strategy.confirmation_interval : "OFF"}</strong></div>
        </div>
        <div className="table-scroll"><table className="data-table signal-table">
          <thead><tr><th>Signal time</th><th>Action</th><th>RSI</th><th>VWAP</th><th>ATR</th><th>Reference stop</th><th>Reference target</th><th>HTF trend</th><th>Reason</th></tr></thead>
          <tbody>{events.slice(-30).reverse().map(signal => <tr key={signal.signal_timestamp}>
            <td>{new Date(signal.signal_timestamp).toLocaleString("en-IN")}</td>
            <td><span className={`signal-action ${signal.action === "ENTER_LONG" ? "enter" : "exit"}`}>{signal.action.replace(/_/g, " ")}</span></td>
            <td>{display(signal.rsi)}</td><td>{display(signal.vwap)}</td><td>{display(signal.atr)}</td>
            <td>{display(signal.reference_stop_loss)}</td><td>{display(signal.reference_target)}</td>
            <td>{signal.confirmation_trend ?? "—"}</td><td>{signal.reason.replace(/_/g, " ")}</td>
          </tr>)}{events.length === 0 && <tr><td colSpan={9} className="empty-cell">No confluence events in this data range.</td></tr>}</tbody>
        </table></div>
        <p className="muted footnote">{result.execution_policy}</p>
      </>}
      {backtest && <div className="backtest-results">
        <h3>Confluence backtest results</h3>
        <div className="explorer-stats result-stats">
          <div><span className="eyebrow">NET P&amp;L</span><strong className={Number(backtest.summary.net_pnl) >= 0 ? "up" : "down"}>₹{display(backtest.summary.net_pnl)}</strong></div>
          <div><span className="eyebrow">ENDING EQUITY</span><strong>₹{display(backtest.summary.ending_equity)}</strong></div>
          <div><span className="eyebrow">TRADES</span><strong>{display(backtest.summary.trade_count)}</strong></div>
          <div><span className="eyebrow">WIN RATE</span><strong>{display(Number(backtest.summary.win_rate) * 100)}%</strong></div>
          <div><span className="eyebrow">MAX DRAWDOWN</span><strong>{display(Number(backtest.summary.max_drawdown) * 100)}%</strong></div>
          <div><span className="eyebrow">TOTAL COSTS</span><strong>₹{display(backtest.summary.total_costs)}</strong></div>
        </div>
        <div className="table-scroll"><table className="data-table"><thead><tr><th>Entry</th><th>Exit</th><th>Entry price</th><th>Exit price</th><th>Net P&amp;L</th><th>Reason</th></tr></thead>
          <tbody>{backtest.trades.map((trade, index) => <tr key={index}><td>{new Date(trade.entry_timestamp).toLocaleString("en-IN")}</td><td>{new Date(trade.exit_timestamp).toLocaleString("en-IN")}</td><td>{display(trade.entry_price)}</td><td>{display(trade.exit_price)}</td><td className={Number(trade.net_pnl) >= 0 ? "up" : "down"}>{display(trade.net_pnl)}</td><td>{trade.exit_reason.replace(/_/g, " ")}</td></tr>)}
          {backtest.trades.length === 0 && <tr><td colSpan={6} className="empty-cell">No completed trades in this range.</td></tr>}</tbody></table></div>
        <p className="muted footnote">Fill timing: {backtest.execution_assumptions.fill_timing}. Costs and slippage are applied. Backtest-only; no paper or live orders.</p>
      </div>}
      {walkForward && <div className="backtest-results walk-forward-results">
        <h3>Out-of-sample walk-forward results</h3>
        <p className="muted small">Compared {walkForward.methodology.parameter_set_count} distinct parameter sets in each training window. Selection maximizes training net P&amp;L minus starting capital × fractional maximum drawdown. Ties prefer higher net P&amp;L, lower drawdown, then more trades. Validation data is never used to choose parameters.</p>
        <div className="explorer-stats result-stats">
          <div><span className="eyebrow">VALIDATION NET P&amp;L</span><strong className={Number(walkForward.out_of_sample_summary.net_pnl) >= 0 ? "up" : "down"}>₹{display(walkForward.out_of_sample_summary.net_pnl)}</strong></div>
          <div><span className="eyebrow">FOLDS</span><strong>{walkForward.fold_count}</strong></div>
          <div><span className="eyebrow">VALIDATION TRADES</span><strong>{display(walkForward.out_of_sample_summary.trade_count)}</strong></div>
          <div><span className="eyebrow">WIN RATE</span><strong>{display(Number(walkForward.out_of_sample_summary.win_rate) * 100)}%</strong></div>
          <div><span className="eyebrow">PROFIT FACTOR</span><strong>{display(walkForward.out_of_sample_summary.profit_factor)}</strong></div>
          <div><span className="eyebrow">PROFITABLE FOLDS</span><strong>{walkForward.out_of_sample_summary.profitable_fold_count}/{walkForward.fold_count} ({display(Number(walkForward.out_of_sample_summary.profitable_fold_rate) * 100)}%)</strong></div>
          <div><span className="eyebrow">AVERAGE WIN</span><strong>₹{display(walkForward.out_of_sample_summary.average_win)}</strong></div>
          <div><span className="eyebrow">AVERAGE LOSS</span><strong>₹{display(walkForward.out_of_sample_summary.average_loss)}</strong></div>
          <div><span className="eyebrow">MAX FOLD DRAWDOWN</span><strong>{display(Number(walkForward.out_of_sample_summary.max_fold_drawdown) * 100)}%</strong></div>
        </div>
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th>Fold</th><th>Training end</th><th>Validation range</th><th>Selected configuration</th><th>Training P&amp;L</th><th>Training risk-adjusted score</th><th>Validation P&amp;L</th><th>Validation trades</th></tr></thead>
          <tbody>{walkForward.folds.map(fold => <tr key={fold.fold}>
            <td>{fold.fold}</td><td>{new Date(fold.training_end).toLocaleString("en-IN")}</td>
            <td>{new Date(fold.validation_start).toLocaleDateString("en-IN")} – {new Date(fold.validation_end).toLocaleDateString("en-IN")}</td>
            <td>EMA {fold.selected_parameters.fast_period}/{fold.selected_parameters.slow_period}<br />RSI {display(fold.selected_parameters.entry_rsi_min)}–{display(fold.selected_parameters.entry_rsi_max)} / exit {display(fold.selected_parameters.exit_rsi_below)}<br />ATR {display(fold.selected_parameters.stop_atr_multiple)}× / {display(fold.selected_parameters.target_atr_multiple)}×</td>
            <td>{display(fold.training_metrics.net_pnl)}</td><td>{display(fold.training_metrics.selection_score)}</td><td className={Number(fold.validation_metrics.net_pnl) >= 0 ? "up" : "down"}>{display(fold.validation_metrics.net_pnl)}</td>
            <td>{fold.validation_trade_count}</td>
          </tr>)}</tbody>
        </table></div>
        <p className="muted footnote">Each fold resets capital. The displayed result is the sum of non-overlapping validation folds; it is not a compounded portfolio curve. Risk-adjusted selection uses training data only; validation results remain held out.</p>
      </div>}
      <p className="paper-safety"><strong>Safety:</strong> Underlying candles are not option prices. This workbench does not select an option contract or submit orders. Use the canonical option selector and lot-sized derivative backtest for contract-specific research.</p>
    </section>
  );
}
