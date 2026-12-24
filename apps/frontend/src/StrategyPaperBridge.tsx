import { useEffect, useMemo, useState } from "react";

type Candle = { instrument_id: string; interval: string; timestamp: string; open: string; high: string; low: string; close: string; volume: number; source: string };
type CandleResponse = { count: number; candles: Candle[] };
type Signal = { signal_timestamp: string; earliest_execution_timestamp: string | null; action: "ENTER_LONG" | "EXIT_LONG" | "HOLD"; reason: string; fast_ema: string | null; slow_ema: string | null; position_after_signal: "LONG" | "FLAT"; execution_status: string };
type SignalResponse = { count: number; signals: Signal[] };
type Contract = { instrument_id: string; trading_symbol: string; underlying_symbol: string; expiry_date: string; strike_price: string; option_type: "CE" | "PE"; lot_size: number; tick_size: string; is_active: boolean };
type ContractResponse = { contracts: Contract[] };
type Preview = { allowed: boolean; reason?: string | null; estimated_entry_price?: string; estimated_debit?: string; available_cash?: string; risk_check?: { estimated_loss_at_stop?: string; risk_percent_of_capital?: string; lots?: number }; note: string; execution_mode: string };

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
function localInput(date: Date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
function money(value?: string) {
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }) : "—";
}

export default function StrategyPaperBridge({ accountId, onRefresh }: { accountId: string; onRefresh: () => void }) {
  const [underlying, setUnderlying] = useState("NIFTY");
  const [interval, setInterval] = useState("5m");
  const [fast, setFast] = useState(9);
  const [slow, setSlow] = useState(21);
  const [from, setFrom] = useState(() => localInput(new Date(Date.now() - 5 * 86400000)));
  const [to, setTo] = useState(() => localInput(new Date()));
  const [signals, setSignals] = useState<Signal[]>([]);
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [signalIndex, setSignalIndex] = useState("");
  const [contractId, setContractId] = useState("");
  const [lots, setLots] = useState("1");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [referencePrice, setReferencePrice] = useState("");
  const [referenceTime, setReferenceTime] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const instrumentId = `NSE:${underlying}:INDEX`;
  const selectedSignal = useMemo(() => signalIndex === "" ? null : signals[Number(signalIndex)] ?? null, [signals, signalIndex]);
  const selectedContract = useMemo(() => contracts.find(c => c.instrument_id === contractId) ?? null, [contracts, contractId]);

  useEffect(() => {
    let active = true;
    setContracts([]); setContractId("");
    api<ContractResponse>(`/api/v1/contracts?${new URLSearchParams({ underlying, instrument_type: "OPTION" })}`)
      .then(r => { if (active) setContracts(r.contracts.filter(c => c.is_active)); })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : "Contract lookup failed."); });
    return () => { active = false; };
  }, [underlying]);

  async function generateSignals() {
    setBusy(true); setError(""); setNotice(""); setSignals([]); setSignalIndex(""); setPreview(null);
    try {
      if (fast < 2 || slow < 3 || fast >= slow) throw new Error("Fast EMA must be at least 2 and lower than slow EMA.");
      const query = new URLSearchParams({ instrument_id: instrumentId, interval, start: new Date(from).toISOString(), end: new Date(to).toISOString(), limit: "50000" });
      const market = await api<CandleResponse>(`/api/v1/market-data/candles?${query}`);
      if (market.candles.length < slow + 1) throw new Error(`Only ${market.candles.length} underlying candles found; at least ${slow + 1} are required.`);
      const result = await api<SignalResponse>("/api/v1/strategies/ema-crossover/signals", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ instrument_id: instrumentId, interval, candles: market.candles, fast_period: fast, slow_period: slow }),
      });
      const entries = result.signals.filter(s => s.action === "ENTER_LONG" && s.earliest_execution_timestamp);
      setSignals(entries);
      setNotice(`Found ${entries.length} confirmed long-entry signal(s). Select one to continue; option contracts are never inferred from the index signal.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Signal generation failed."); }
    finally { setBusy(false); }
  }

  async function loadContractReference() {
    if (!selectedSignal || !selectedContract) throw new Error("Select a confirmed entry signal and a registered option contract.");
    const start = new Date(selectedSignal.earliest_execution_timestamp!);
    const end = new Date(to);
    if (start >= end) throw new Error("The signal has no eligible historical execution window in the selected range.");
    const query = new URLSearchParams({ instrument_id: contractId, interval, start: start.toISOString(), end: end.toISOString(), limit: "50000" });
    const market = await api<CandleResponse>(`/api/v1/market-data/candles?${query}`);
    const candle = market.candles.find(item => new Date(item.timestamp).getTime() === start.getTime());
    if (!candle) throw new Error("No option candle exists at the exact next-candle execution timestamp. Candidate blocked; import matching contract candles rather than using a later candle.");
    // The paper engine fills queued entries at the next processed candle open.
    // Use that same candle-open price for preflight, not its later close.
    setReferencePrice(candle.open);
    setReferenceTime(candle.timestamp);
    return candle.open;
  }

  async function runPreflight() {
    setBusy(true); setError(""); setNotice(""); setPreview(null);
    try {
      const entry = await loadContractReference();
      const result = await api<Preview>("/api/v1/paper/orders/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ account_id: accountId, contract_id: contractId, lots: Number(lots), entry_price: entry, stop_loss_price: stop, target_price: target }),
      });
      setPreview(result);
      setNotice(result.allowed ? "Risk preflight passed. Review the estimate and explicitly approve below; actual fill-time controls still apply." : `Risk preflight blocked: ${result.reason ?? "risk limits not satisfied"}.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Risk preflight failed."); }
    finally { setBusy(false); }
  }

  async function approvePaperOrder() {
    setBusy(true); setError(""); setNotice("");
    try {
      // Refresh the reference and risk decision immediately before explicit approval.
      const entry = await loadContractReference();
      const current = await api<Preview>("/api/v1/paper/orders/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ account_id: accountId, contract_id: contractId, lots: Number(lots), entry_price: entry, stop_loss_price: stop, target_price: target }),
      });
      setPreview(current);
      if (!current.allowed) throw new Error(`Risk preflight blocked: ${current.reason ?? "risk limits not satisfied"}`);
      const order = await api<{ status: string; order_id: string }>("/api/v1/paper/orders/entry", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ account_id: accountId, client_order_id: `strategy-paper-${crypto.randomUUID()}`, contract_id: contractId, lots: Number(lots), stop_loss_price: stop, target_price: target }),
      });
      setNotice(`Explicitly approved paper order ${order.order_id}: ${order.status}. It remains pending until a later replay candle; fill-time risk checks can still reject it.`);
      onRefresh();
    } catch (e) { setError(e instanceof Error ? e.message : "Paper order submission failed."); }
    finally { setBusy(false); }
  }

  const valid = selectedSignal && selectedContract && Number.isInteger(Number(lots)) && Number(lots) > 0 && Number(lots) <= 1000
    && Number(stop) > 0 && Number(target) > Number(stop) && Number(referencePrice) > Number(stop) && Number(target) > Number(referencePrice);

  return <div className="paper-subsection strategy-paper-bridge">
    <div className="panel-heading"><div><span className="eyebrow">MANUAL STRATEGY APPROVAL</span><h3>Signal-to-paper candidate</h3></div><span className="muted tiny">Paper only · manual approval</span></div>
    <p className="muted tiny">Signals use stored underlying-index candles. You must choose the option contract yourself. The bridge requires an actual option candle at the exact next-candle eligibility time and uses its open as the fill estimate; no later candle or index price is substituted.</p>
    <div className="replay-grid">
      <label>Underlying<select value={underlying} onChange={e => { setUnderlying(e.target.value); setSignals([]); setPreview(null); }}><option value="NIFTY">NIFTY</option><option value="BANKNIFTY">BANKNIFTY</option></select></label>
      <label>Interval<select value={interval} onChange={e => { setInterval(e.target.value); setSignals([]); setPreview(null); }}><option>1m</option><option>3m</option><option>5m</option><option>15m</option><option>30m</option><option>1h</option><option>1d</option></select></label>
      <label>Fast EMA<input type="number" min="2" value={fast} onChange={e => setFast(Number(e.target.value))}/></label>
      <label>Slow EMA<input type="number" min="3" value={slow} onChange={e => setSlow(Number(e.target.value))}/></label>
      <label>From<input type="datetime-local" value={from} onChange={e => setFrom(e.target.value)}/></label>
      <label>To<input type="datetime-local" value={to} onChange={e => setTo(e.target.value)}/></label>
      <button className="refresh-button" disabled={busy || !from || !to || new Date(from) >= new Date(to)} onClick={() => void generateSignals()}>{busy ? "Working…" : "Generate entry candidates"}</button>
    </div>
    {signals.length > 0 && <div className="replay-grid">
      <label className="contract-select-label">Confirmed entry signal<select value={signalIndex} onChange={e => { setSignalIndex(e.target.value); setPreview(null); setReferencePrice(""); }}><option value="">Select signal</option>{signals.map((s,i) => <option key={s.signal_timestamp} value={String(i)}>{new Date(s.signal_timestamp).toLocaleString("en-IN")} · eligible {new Date(s.earliest_execution_timestamp!).toLocaleString("en-IN")}</option>)}</select></label>
      <label className="contract-select-label">Registered option contract<select value={contractId} onChange={e => { setContractId(e.target.value); setPreview(null); setReferencePrice(""); }}><option value="">Select actual option contract</option>{contracts.map(c => <option key={c.instrument_id} value={c.instrument_id}>{c.trading_symbol} · {c.option_type} {c.strike_price} · {c.expiry_date} · lot {c.lot_size}</option>)}</select></label>
      <label>Lots<input type="number" min="1" max="1000" value={lots} onChange={e => { setLots(e.target.value); setPreview(null); }}/></label>
      <label>Stop-loss<input type="number" min="0.01" step="0.05" value={stop} onChange={e => { setStop(e.target.value); setPreview(null); }}/></label>
      <label>Target<input type="number" min="0.01" step="0.05" value={target} onChange={e => { setTarget(e.target.value); setPreview(null); }}/></label>
    </div>}
    {referencePrice && <p className="muted tiny">Option eligible-candle open: {money(referencePrice)} at {new Date(referenceTime).toLocaleString("en-IN")} (exact next-candle open; estimate only).</p>}
    {signals.length > 0 && <div className="replay-actions">
      <button className="refresh-button secondary-action" disabled={busy || !selectedSignal || !selectedContract || !Number.isInteger(Number(lots)) || Number(lots) < 1 || Number(stop) <= 0 || Number(target) <= Number(stop)} onClick={() => void runPreflight()}>{busy ? "Checking…" : "Run risk preflight"}</button>
      <button className="refresh-button" disabled={busy || !valid || !preview?.allowed} onClick={() => void approvePaperOrder()}>{busy ? "Processing…" : "Approve & queue paper order"}</button>
    </div>}
    {error && <div className="notice paper-error" role="alert">{error}</div>}
    {notice && <p className="explorer-feedback" role="status">{notice}</p>}
    {preview && <div className="contract-detail-strip"><strong>{preview.allowed ? "PREFLIGHT PASSED" : "PREFLIGHT BLOCKED"}</strong><span>Estimated debit: {money(preview.estimated_debit)}</span><span>Available cash: {money(preview.available_cash)}</span><span>Estimated stop loss: {money(preview.risk_check?.estimated_loss_at_stop)}</span><span>{preview.note}</span></div>}
    <p className="paper-safety"><strong>Safety:</strong> This action only queues a simulated long-option order. It does not execute a broker order. Actual next-candle fill price and account risk are checked again by the paper engine.</p>
  </div>;
}
