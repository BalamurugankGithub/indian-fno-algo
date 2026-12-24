import { useEffect, useMemo, useState } from "react";

type Props = { accountId: string; onRefresh: () => void };
type Contract = {
  instrument_id: string; exchange: string; trading_symbol: string;
  underlying_symbol: string; expiry_date: string; strike_price: string;
  option_type: "CE" | "PE"; lot_size: number; tick_size: string; is_active: boolean;
};
type ContractResponse = { count: number; contracts: Contract[] };
type Candle = { timestamp: string; close: string; open: string };
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[] };
type RiskPreview = {
  allowed: boolean; reason: string | null; requested_lots: number; quantity: number;
  estimated_entry_price: string; estimated_debit: string; available_cash: string;
  risk_check: { estimated_loss_at_stop?: string; risk_percent_of_capital?: string; lots?: number; reason?: string };
  note: string; execution_mode: string;
};
type ReplayResult = {
  status: string; provider: string; processed_candles: number;
  execution_mode: string; results: Array<{ result: { filled_order_ids?: string[]; rejected_orders?: Array<{ order_id: string; reason: string }>; automatic_exit_order_ids?: string[] } }>;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* keep response text */ }
    throw new Error(message);
  }
  return body ? JSON.parse(body) as T : {} as T;
}
function utc(value: string) { return new Date(value).toISOString(); }
function localDateTime(daysAgo: number) {
  const date = new Date();
  date.setDate(date.getDate() - daysAgo);
  date.setSeconds(0, 0);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
function contractLabel(contract: Contract) {
  return `${contract.trading_symbol} · ${contract.option_type} ${contract.strike_price} · ${contract.expiry_date} · lot ${contract.lot_size}`;
}

export default function PaperReplayWorkflow({ accountId, onRefresh }: Props) {
  const [underlying, setUnderlying] = useState("NIFTY");
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [contractId, setContractId] = useState("");
  const [contractsLoading, setContractsLoading] = useState(false);
  const [lots, setLots] = useState("1");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [interval, setInterval] = useState("5m");
  const [start, setStart] = useState(localDateTime(5));
  const [end, setEnd] = useState(localDateTime(0));
  const [working, setWorking] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [dataCount, setDataCount] = useState<number | null>(null);\n  const [riskPreview, setRiskPreview] = useState<RiskPreview | null>(null);
  const selectedContract = useMemo(() => contracts.find(contract => contract.instrument_id === contractId) ?? null, [contracts, contractId]);

  useEffect(() => {
    let active = true;
    setContractsLoading(true);
    setContracts([]);
    setContractId("");
    setDataCount(null);
    request<ContractResponse>(`/api/v1/contracts?${new URLSearchParams({ underlying, instrument_type: "OPTION" })}`)
      .then(result => { if (active) setContracts(result.contracts.filter(contract => contract.is_active)); })
      .catch(err => { if (active) setError(err instanceof Error ? err.message : "Unable to load registered option contracts."); })
      .finally(() => { if (active) setContractsLoading(false); });
    return () => { active = false; };
  }, [underlying]);

  async function verifyContractCandles() {
    if (!contractId || !start || !end || new Date(start).getTime() >= new Date(end).getTime()) {
      throw new Error("Select a registered contract and a valid historical candle range first.");
    }
    const query = new URLSearchParams({
      instrument_id: contractId, interval, start: utc(start), end: utc(end), limit: "50000",
    });
    const result = await request<CandleResponse>(`/api/v1/market-data/candles?${query.toString()}`);
    setDataCount(result.count);
    if (result.count === 0) {
      throw new Error("No stored candles exist for this exact option contract, interval and date range. Import authorized option-contract candles before queuing or replaying.");
    }
    return result;
  }

  async function previewRisk() {
    setWorking(true); setError(""); setMessage(""); setRiskPreview(null);
    try {
      const market = await verifyContractCandles();
      const latestClose = market.candles[market.candles.length - 1]?.close;
      if (!latestClose) throw new Error("The selected contract has no usable closing price for a risk estimate.");
      const preview = await request<RiskPreview>("/api/v1/paper/orders/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: accountId, contract_id: contractId, lots: Number(lots),
          entry_price: latestClose, stop_loss_price: stop, target_price: target,
        }),
      });
      setRiskPreview(preview);
      setMessage(preview.allowed
        ? `Risk preflight passed for ${preview.requested_lots} lot(s). Estimated debit ₹${Number(preview.estimated_debit).toLocaleString("en-IN")} against ₹${Number(preview.available_cash).toLocaleString("en-IN")} available cash. This is an estimate, not a fill approval.`
        : `Risk preflight blocked: ${preview.reason ?? "Risk limits not satisfied"}.`);
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to preview paper risk."); }
    finally { setWorking(false); }
  }

  async function queueEntry() {
    setWorking(true); setError(""); setMessage(""); setRiskPreview(null);
    try {
      const market = await verifyContractCandles();
      const latestClose = market.candles[market.candles.length - 1]?.close;
      if (!latestClose) throw new Error("The selected contract has no usable closing price for a risk estimate.");
      const preflight = await request<RiskPreview>("/api/v1/paper/orders/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: accountId, contract_id: contractId, lots: Number(lots),
          entry_price: latestClose, stop_loss_price: stop, target_price: target,
        }),
      });
      setRiskPreview(preflight);
      if (!preflight.allowed) throw new Error(`Paper entry blocked by risk preflight: ${preflight.reason ?? "risk limits not satisfied"}`);
      const result = await request<{ status: string; order_id: string; idempotent_replay?: boolean }>("/api/v1/paper/orders/entry", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: accountId,
          client_order_id: `manual-paper-entry-${crypto.randomUUID()}`,
          contract_id: contractId,
          lots: Number(lots),
          stop_loss_price: stop,
          target_price: target,
        }),
      });
      setMessage(`Paper entry queued: ${result.status}. ${market.count} exact-contract candles are available; latest stored close ${latestClose}. The engine will re-check stop/target, available cash and account risk limits at the next replayed candle open.`);
      onRefresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to queue paper entry."); }
    finally { setWorking(false); }
  }

  async function replay() {
    setWorking(true); setError(""); setMessage("");
    try {
      const market = await verifyContractCandles();
      const result = await request<ReplayResult>("/api/v1/market-data/replay/paper", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: accountId, instrument_id: contractId, interval,
          start: utc(start), end: utc(end), limit: 50000,
        }),
      });
      const fills = result.results.reduce((sum, item) => sum + (item.result.filled_order_ids?.length ?? 0), 0);
      const rejects = result.results.reduce((sum, item) => sum + (item.result.rejected_orders?.length ?? 0), 0);
      const exits = result.results.reduce((sum, item) => sum + (item.result.automatic_exit_order_ids?.length ?? 0), 0);
      setMessage(`Replay ${result.status}: ${result.processed_candles} of ${market.count} available candles processed; ${fills} fills, ${rejects} rejected orders, ${exits} automatic exits. Execution mode: ${result.execution_mode}.`);
      onRefresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Historical replay failed."); }
    finally { setWorking(false); }
  }

  const validEntry = selectedContract && Number(lots) >= 1 && Number.isInteger(Number(lots)) && Number(lots) <= 1000
    && Number(stop) > 0 && Number(target) > Number(stop);
  const validReplay = selectedContract && start && end && new Date(start).getTime() < new Date(end).getTime();

  return (
    <div className="paper-subsection replay-workflow">
      <div className="panel-heading"><div><span className="eyebrow">CONTROLLED HISTORICAL SIMULATION</span><h3>Contract-aware paper order &amp; replay</h3></div><span className="muted tiny">Registered option contracts only</span></div>
      <p className="muted tiny replay-intro">Choose an active option from the canonical contract registry. Before queueing an entry or replaying, the workbench verifies that historical candles exist for that exact contract, interval and time range.</p>
      <div className="replay-grid contract-selection-grid">
        <label>Underlying<select value={underlying} onChange={e => setUnderlying(e.target.value)}><option value="NIFTY">NIFTY</option><option value="BANKNIFTY">BANKNIFTY</option></select></label>
        <label className="contract-select-label">Registered option contract<select value={contractId} onChange={e => { setContractId(e.target.value); setDataCount(null); setRiskPreview(null); }} disabled={contractsLoading || contracts.length === 0}><option value="">{contractsLoading ? "Loading contracts…" : contracts.length ? "Select an option contract" : "No active contracts registered"}</option>{contracts.map(contract => <option key={contract.instrument_id} value={contract.instrument_id}>{contractLabel(contract)}</option>)}</select></label>
        <label>Lots<input type="number" min="1" max="1000" step="1" value={lots} onChange={e => { setLots(e.target.value); setRiskPreview(null); }} /></label>
      </div>
      {selectedContract && <div className="contract-detail-strip"><span><strong>{selectedContract.trading_symbol}</strong></span><span>Lot size: {selectedContract.lot_size}</span><span>Tick: {selectedContract.tick_size}</span><span>Contract ID: {selectedContract.instrument_id}</span></div>}
      <div className="replay-grid">
        <label>Stop-loss price<input type="number" min="0.01" step={selectedContract?.tick_size ?? "0.05"} value={stop} onChange={e => { setStop(e.target.value); setRiskPreview(null); }} placeholder="e.g. 95" /></label>
        <label>Target price<input type="number" min="0.01" step={selectedContract?.tick_size ?? "0.05"} value={target} onChange={e => { setTarget(e.target.value); setRiskPreview(null); }} placeholder="e.g. 125" /></label>
        <label>Interval<select value={interval} onChange={e => { setInterval(e.target.value); setDataCount(null); }}><option value="1m">1 minute</option><option value="3m">3 minutes</option><option value="5m">5 minutes</option><option value="15m">15 minutes</option><option value="30m">30 minutes</option><option value="1h">1 hour</option><option value="1d">1 day</option></select></label>
      </div>
      <div className="replay-grid replay-range">
        <label>Start (local time)<input type="datetime-local" value={start} onChange={e => { setStart(e.target.value); setDataCount(null); }} /></label>
        <label>End (local time)<input type="datetime-local" value={end} onChange={e => { setEnd(e.target.value); setDataCount(null); }} /></label>
      </div>
      {dataCount !== null && <p className="muted tiny contract-data-status">{dataCount.toLocaleString("en-IN")} stored candles verified for the selected contract and range.</p>}
      <div className="replay-actions">
        <button className="refresh-button" disabled={working || !validEntry || !validReplay} onClick={() => void queueEntry()}>{working ? "Checking…" : "Verify data & queue paper entry"}</button>
        <button className="refresh-button secondary-action" disabled={working || !validReplay} onClick={() => void replay()}>{working ? "Processing…" : "Verify data & replay candles"}</button>
      </div>
      {riskPreview && <div className={`notice replay-result ${riskPreview.allowed ? "" : "paper-error"}`} role="status">
        <strong>{riskPreview.allowed ? "Preflight passed" : "Preflight blocked"}</strong>
        <span> · Estimated entry ₹{Number(riskPreview.estimated_entry_price).toLocaleString("en-IN")} · {riskPreview.quantity} units · Estimated debit ₹{Number(riskPreview.estimated_debit).toLocaleString("en-IN")}</span>
        {riskPreview.risk_check.estimated_loss_at_stop && <span> · Estimated loss at stop ₹{Number(riskPreview.risk_check.estimated_loss_at_stop).toLocaleString("en-IN")}</span>}
        {riskPreview.reason && <span> · {riskPreview.reason.replace(/_/g, " ")}</span>}
        <p>{riskPreview.note}</p>
      </div>}
      {riskPreview && <div className={`notice replay-result ${riskPreview.allowed ? "" : "paper-error"}`} role="status">
        <strong>{riskPreview.allowed ? "Preflight passed" : "Preflight blocked"}</strong>
        <span> · Estimated entry ₹{Number(riskPreview.estimated_entry_price).toLocaleString("en-IN")} · {riskPreview.quantity} units · Estimated debit ₹{Number(riskPreview.estimated_debit).toLocaleString("en-IN")}</span>
        {riskPreview.risk_check.estimated_loss_at_stop && <span> · Estimated loss at stop ₹{Number(riskPreview.risk_check.estimated_loss_at_stop).toLocaleString("en-IN")}</span>}
        {riskPreview.reason && <span> · {riskPreview.reason.replace(/_/g, " ")}</span>}
        <p>{riskPreview.note}</p>
      </div>}
      {message && <div className="notice replay-result" role="status">{message}</div>}
      {error && <div className="notice paper-error" role="alert">{error}</div>}
      <p className="paper-safety"><strong>Risk gate:</strong> The paper engine validates available cash, whole-lot position sizing, daily loss limits, aggregate open risk, stop/target versus actual next-candle fill, fees and slippage before accepting a fill. A queued order is not a guaranteed fill and may be rejected at replay.</p>
      <p className="paper-safety"><strong>Safety:</strong> Only exact registered option-contract candles are used. Index candles cannot be substituted for option prices. This changes only the selected simulated account; no broker connection or live order is involved.</p>
    </div>
  );
}
