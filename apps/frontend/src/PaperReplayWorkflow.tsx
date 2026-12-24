import { useState } from "react";

type Props = { accountId: string; onRefresh: () => void };
type ReplayResult = {
  status: string; provider: string; processed_candles: number;
  execution_mode: string; results: Array<{ result: { filled_order_ids?: string[]; rejected_orders?: Array<{ order_id: string; reason: string }>; automatic_exit_order_ids?: string[] } }>;
};

async function post<T>(path: string, payload: unknown): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* keep response text */ }
    throw new Error(message);
  }
  return JSON.parse(body) as T;
}
function utc(value: string) { return new Date(value).toISOString(); }

export default function PaperReplayWorkflow({ accountId, onRefresh }: Props) {
  const [contractId, setContractId] = useState("");
  const [lots, setLots] = useState("1");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [interval, setInterval] = useState("5m");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [working, setWorking] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function queueEntry() {
    setWorking(true); setError(""); setMessage("");
    try {
      const result = await post<{ status: string; order_id: string; idempotent_replay?: boolean }>("/api/v1/paper/orders/entry", {
        account_id: accountId,
        client_order_id: `manual-paper-entry-${crypto.randomUUID()}`,
        contract_id: contractId.trim(),
        lots: Number(lots),
        stop_loss_price: stop,
        target_price: target,
      });
      setMessage(`Paper entry queued: ${result.status}. It will be evaluated at the next replayed candle open.`);
      onRefresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to queue paper entry."); }
    finally { setWorking(false); }
  }

  async function replay() {
    setWorking(true); setError(""); setMessage("");
    try {
      const result = await post<ReplayResult>("/api/v1/market-data/replay/paper", {
        account_id: accountId,
        instrument_id: contractId.trim(),
        interval,
        start: utc(start),
        end: utc(end),
        limit: 50000,
      });
      const fills = result.results.reduce((sum, item) => sum + (item.result.filled_order_ids?.length ?? 0), 0);
      const rejects = result.results.reduce((sum, item) => sum + (item.result.rejected_orders?.length ?? 0), 0);
      const exits = result.results.reduce((sum, item) => sum + (item.result.automatic_exit_order_ids?.length ?? 0), 0);
      setMessage(`Replay ${result.status}: ${result.processed_candles} candles processed; ${fills} fills, ${rejects} rejected orders, ${exits} automatic exits. Execution mode: ${result.execution_mode}.`);
      onRefresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Historical replay failed."); }
    finally { setWorking(false); }
  }

  const validEntry = contractId.trim() && Number(lots) >= 1 && Number.isInteger(Number(lots)) && Number(stop) > 0 && Number(target) > Number(stop);
  const validReplay = contractId.trim() && start && end && new Date(start).getTime() < new Date(end).getTime();

  return (
    <div className="paper-subsection replay-workflow">
      <div className="panel-heading"><div><span className="eyebrow">CONTROLLED HISTORICAL SIMULATION</span><h3>Paper order &amp; candle replay</h3></div><span className="muted tiny">Registered option contracts only</span></div>
      <p className="muted tiny replay-intro">Queue a simulated long-option entry, then replay stored candles for that exact contract. Pending entries fill at the next processed candle open; existing stop-loss and target rules are evaluated by the paper engine.</p>
      <div className="replay-grid">
        <label>Contract ID<input value={contractId} onChange={e => setContractId(e.target.value)} placeholder="Exact registered option contract ID" /></label>
        <label>Lots<input type="number" min="1" max="1000" step="1" value={lots} onChange={e => setLots(e.target.value)} /></label>
        <label>Stop-loss price<input type="number" min="0.01" step="0.05" value={stop} onChange={e => setStop(e.target.value)} placeholder="e.g. 95" /></label>
        <label>Target price<input type="number" min="0.01" step="0.05" value={target} onChange={e => setTarget(e.target.value)} placeholder="e.g. 125" /></label>
      </div>
      <button className="refresh-button" disabled={working || !validEntry} onClick={() => void queueEntry()}>{working ? "Processing…" : "Queue paper entry"}</button>
      <div className="replay-divider" />
      <div className="replay-grid replay-range">
        <label>Interval<select value={interval} onChange={e => setInterval(e.target.value)}><option value="1m">1 minute</option><option value="3m">3 minutes</option><option value="5m">5 minutes</option><option value="15m">15 minutes</option><option value="30m">30 minutes</option><option value="1h">1 hour</option><option value="1d">1 day</option></select></label>
        <label>Start (local time)<input type="datetime-local" value={start} onChange={e => setStart(e.target.value)} /></label>
        <label>End (local time)<input type="datetime-local" value={end} onChange={e => setEnd(e.target.value)} /></label>
      </div>
      <button className="refresh-button" disabled={working || !validReplay} onClick={() => void replay()}>{working ? "Processing…" : "Replay historical candles"}</button>
      {message && <div className="notice replay-result" role="status">{message}</div>}
      {error && <div className="notice paper-error" role="alert">{error}</div>}
      <p className="paper-safety"><strong>Replay safety:</strong> This changes only the selected simulated paper account. It does not use index candles as option prices, connect to a broker, or place live orders. Replay timestamps must be later than that account's previous replay watermark for the same contract and interval.</p>
    </div>
  );
}
