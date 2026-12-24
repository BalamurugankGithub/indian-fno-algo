import { useEffect, useMemo, useState } from "react";

type Signal = {
  signal_timestamp: string;
  earliest_execution_timestamp: string | null;
  action: "ENTER_LONG" | "EXIT_LONG" | "HOLD";
  reason: string;
};
type Contract = {
  instrument_id: string; trading_symbol: string; underlying_symbol: string;
  expiry_date: string; strike_price: string; option_type: "CE" | "PE";
  lot_size: number; tick_size: string; is_active: boolean;
};
type ContractResponse = { count: number; contracts: Contract[] };
type Candle = { timestamp: string; open: string; close: string };
type CandleResponse = { count: number; candles: Candle[] };
type RiskPreview = {
  allowed: boolean; reason: string | null; quantity: number;
  estimated_entry_price: string; estimated_debit: string; available_cash: string;
  note: string; execution_mode: string;
};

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
const intervalMs: Record<string, number> = {
  "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
  "30m": 1_800_000, "1h": 3_600_000, "1d": 86_400_000,
};
function label(contract: Contract) {
  return `${contract.trading_symbol} · ${contract.option_type} ${contract.strike_price} · ${contract.expiry_date} · lot ${contract.lot_size}`;
}

export default function StrategyPaperCandidate({ signal, underlying, interval, onQueued }: {
  signal: Signal; underlying: string; interval: string; onQueued: () => void;
}) {
  const [accountId, setAccountId] = useState("");
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [contractId, setContractId] = useState("");
  const [lots, setLots] = useState("1");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [loadingContracts, setLoadingContracts] = useState(false);
  const [working, setWorking] = useState(false);
  const [preview, setPreview] = useState<RiskPreview | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const selected = useMemo(() => contracts.find(item => item.instrument_id === contractId) ?? null, [contracts, contractId]);

  useEffect(() => {
    let active = true;
    setLoadingContracts(true); setContracts([]); setContractId(""); setPreview(null);
    api<ContractResponse>(`/api/v1/contracts?${new URLSearchParams({ underlying, instrument_type: "OPTION" })}`)
      .then(result => { if (active) setContracts(result.contracts.filter(item => item.is_active)); })
      .catch(err => { if (active) setError(err instanceof Error ? err.message : "Unable to load option contracts."); })
      .finally(() => { if (active) setLoadingContracts(false); });
    return () => { active = false; };
  }, [underlying]);

  async function exactExecutionCandle() {
    if (!signal.earliest_execution_timestamp) throw new Error("This signal has no next-candle execution timestamp.");
    if (!selected) throw new Error("Select an active registered option contract.");
    const startMs = new Date(signal.earliest_execution_timestamp).getTime();
    if (!Number.isFinite(startMs)) throw new Error("Signal execution timestamp is invalid.");
    const duration = intervalMs[interval];
    if (!duration) throw new Error("Unsupported signal interval.");
    const query = new URLSearchParams({
      instrument_id: selected.instrument_id,
      interval,
      start: new Date(startMs).toISOString(),
      end: new Date(startMs + duration).toISOString(),
      limit: "10",
    });
    const result = await api<CandleResponse>(`/api/v1/market-data/candles?${query}`);
    const candle = result.candles.find(item => new Date(item.timestamp).getTime() === startMs);
    if (!candle) {
      throw new Error("No option candle exists at the exact next-candle execution timestamp. Candidate blocked; import matching contract candles rather than substituting an index price.");
    }
    return candle;
  }

  async function runPreflight() {
    if (!accountId.trim()) throw new Error("Enter an existing paper account ID.");
    if (!Number.isInteger(Number(lots)) || Number(lots) < 1 || Number(lots) > 1000) throw new Error("Lots must be a whole number between 1 and 1000.");
    const stopPrice = Number(stop), targetPrice = Number(target);
    if (!(stopPrice > 0 && targetPrice > stopPrice)) throw new Error("Enter a positive stop loss below the target.");
    const candle = await exactExecutionCandle();
    if (!(Number(stop) < Number(candle.open) && Number(target) > Number(candle.open))) {
      throw new Error("Stop loss and target must bracket the selected option candle's open price.");
    }
    return api<RiskPreview>("/api/v1/paper/orders/preview", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        account_id: accountId.trim(), contract_id: selected!.instrument_id,
        lots: Number(lots), entry_price: candle.open,
        stop_loss_price: stop, target_price: target,
      }),
    });
  }

  async function previewRisk() {
    setWorking(true); setError(""); setMessage(""); setPreview(null);
    try {
      const result = await runPreflight();
      setPreview(result);
      setMessage(result.allowed
        ? `Preflight passed. Estimated entry ₹${Number(result.estimated_entry_price).toLocaleString("en-IN")}, quantity ${result.quantity}, estimated debit ₹${Number(result.estimated_debit).toLocaleString("en-IN")}.`
        : `Candidate blocked: ${result.reason ?? "risk limits not satisfied"}.`);
    } catch (err) { setError(err instanceof Error ? err.message : "Risk preflight failed."); }
    finally { setWorking(false); }
  }

  async function approveAndQueue() {
    setWorking(true); setError(""); setMessage(""); setPreview(null);
    try {
      const result = await runPreflight();
      setPreview(result);
      if (!result.allowed) throw new Error(`Paper candidate blocked: ${result.reason ?? "risk limits not satisfied"}`);
      const order = await api<{ status: string; order_id: string }>("/api/v1/paper/orders/entry", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: accountId.trim(),
          client_order_id: `ema-paper-${crypto.randomUUID()}`,
          contract_id: selected!.instrument_id,
          lots: Number(lots),
          stop_loss_price: stop,
          target_price: target,
        }),
      });
      setMessage(`Approved and queued paper order ${order.order_id} (${order.status}). It remains pending until matching option candles are replayed from the signal's next-candle timestamp. The fill-time engine risk gate remains authoritative.`);
      onQueued();
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to queue paper candidate."); }
    finally { setWorking(false); }
  }

  const canSubmit = signal.action === "ENTER_LONG" && Boolean(signal.earliest_execution_timestamp) && Boolean(selected)
    && Boolean(accountId.trim()) && Number.isInteger(Number(lots)) && Number(lots) >= 1
    && Number(stop) > 0 && Number(target) > Number(stop);

  return (
    <div className="strategy-candidate">
      <div className="panel-heading"><div><span className="eyebrow">MANUAL PAPER APPROVAL</span><h3>EMA entry candidate</h3></div><span className="muted tiny">No broker execution</span></div>
      <p className="muted small">Underlying signal: {underlying} · {interval} · {new Date(signal.signal_timestamp).toLocaleString("en-IN")}. Select the exact option contract yourself; the platform does not infer strikes or expiry.</p>
      <div className="replay-grid">
        <label>Existing paper account ID<input value={accountId} onChange={e => { setAccountId(e.target.value); setPreview(null); }} placeholder="Paper account ID" /></label>
        <label>Registered option contract<select value={contractId} disabled={loadingContracts || contracts.length === 0} onChange={e => { setContractId(e.target.value); setPreview(null); }}><option value="">{loadingContracts ? "Loading…" : contracts.length ? "Select contract" : "No active options registered"}</option>{contracts.map(item => <option key={item.instrument_id} value={item.instrument_id}>{label(item)}</option>)}</select></label>
        <label>Lots<input type="number" min="1" max="1000" step="1" value={lots} onChange={e => { setLots(e.target.value); setPreview(null); }} /></label>
        <label>Stop-loss<input type="number" min="0.01" step={selected?.tick_size ?? "0.05"} value={stop} onChange={e => { setStop(e.target.value); setPreview(null); }} /></label>
        <label>Target<input type="number" min="0.01" step={selected?.tick_size ?? "0.05"} value={target} onChange={e => { setTarget(e.target.value); setPreview(null); }} /></label>
      </div>
      {selected && <p className="muted tiny">Selected {label(selected)} · ID {selected.instrument_id}</p>}
      <div className="replay-actions">
        <button className="refresh-button secondary-action" disabled={working || !canSubmit} onClick={() => void previewRisk()}>{working ? "Checking…" : "Preview exact-candle risk"}</button>
        <button className="refresh-button" disabled={working || !canSubmit} onClick={() => void approveAndQueue()}>{working ? "Checking…" : "Approve & queue paper order"}</button>
      </div>
      {preview && <div className={`notice replay-result ${preview.allowed ? "" : "paper-error"}`} role="status"><strong>{preview.allowed ? "Risk preflight passed" : "Risk preflight blocked"}</strong><p>{preview.note}</p></div>}
      {message && <p className="explorer-feedback" role="status">{message}</p>}
      {error && <div className="notice paper-error" role="alert">{error}</div>}
      <p className="paper-safety"><strong>Execution boundary:</strong> This uses the option candle at the exact next-candle timestamp, never the index price. Approval only queues a paper order; historical replay is still required for a simulated fill. Risk is rechecked at fill time.</p>
    </div>
  );
}
