import { useCallback, useEffect, useState } from "react";

type Contract = { expiry_date: string };
type ContractList = { count: number; contracts: Contract[] };
type OptionSide = {
  instrument_id: string;
  trading_symbol: string;
  lot_size: number;
  ltp: string | null;
  bid: string | null;
  ask: string | null;
  volume: number | null;
  open_interest: number | null;
  received_at: string | null;
};
type StrikeRow = { strike_price: string; CE: OptionSide | null; PE: OptionSide | null };
type ChainResponse = {
  underlying: string;
  expiry_date: string;
  strikes: StrikeRow[];
  subscribed_contracts: number;
  live_order_execution: string;
};
type SubscribeResponse = {
  status: string;
  spot_price: string;
  strike_count: number;
  subscribed_contracts: number;
};

function fmt(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  return Number.isFinite(number) ? number.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try {
      const parsed = JSON.parse(body);
      message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed);
    } catch { /* retain response text */ }
    throw new Error(message);
  }
  return body ? JSON.parse(body) as T : {} as T;
}

export default function LiveOptionChain() {
  const [underlying, setUnderlying] = useState("NIFTY");
  const [expiries, setExpiries] = useState<string[]>([]);
  const [expiry, setExpiry] = useState("");
  const [chain, setChain] = useState<ChainResponse | null>(null);
  const [spot, setSpot] = useState("—");
  const [status, setStatus] = useState("SELECT AN EXPIRY");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [updated, setUpdated] = useState<Date | null>(null);

  useEffect(() => {
    let active = true;
    setExpiries([]);
    setExpiry("");
    setChain(null);
    setError("");
    void request<ContractList>(`/api/v1/contracts?underlying=${underlying}&instrument_type=OPTION`)
      .then(result => {
        if (!active) return;
        const dates = [...new Set(result.contracts.map(item => item.expiry_date).filter(Boolean))].sort();
        setExpiries(dates);
        setExpiry(dates[0] ?? "");
        if (!dates.length) setStatus("NO CANONICAL CONTRACTS");
      })
      .catch(err => {
        if (!active) return;
        setStatus("CONTRACT DATA UNAVAILABLE");
        setError(err instanceof Error ? err.message : "Unable to load option expiries");
      });
    return () => { active = false; };
  }, [underlying]);

  const refreshChain = useCallback(async () => {
    if (!expiry) return;
    try {
      const result = await request<ChainResponse>(
        `/api/v1/market-data/option-chain?underlying=${underlying}&expiry_date=${expiry}`
      );
      setChain(result);
      setError("");
      setStatus("SUBSCRIBED");
      setUpdated(new Date());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to refresh live option chain");
    }
  }, [underlying, expiry]);

  const subscribeChain = useCallback(async () => {
    if (!expiry) return;
    setLoading(true);
    setChain(null);
    setError("");
    setStatus("SUBSCRIBING");
    try {
      const result = await request<SubscribeResponse>("/api/v1/market-data/option-chain/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ underlying, expiry_date: expiry, strikes_each_side: 5 }),
      });
      setSpot(result.spot_price);
      setStatus("SUBSCRIBED");
      await refreshChain();
    } catch (err) {
      setStatus("WAITING FOR FEED");
      setError(err instanceof Error ? err.message : "Unable to subscribe to the selected option chain");
    } finally {
      setLoading(false);
    }
  }, [underlying, expiry, refreshChain]);

  useEffect(() => {
    if (!expiry) return;
    void subscribeChain();
  }, [expiry, subscribeChain]);

  useEffect(() => {
    if (!expiry || status !== "SUBSCRIBED") return;
    const timer = window.setInterval(() => void refreshChain(), 2000);
    return () => window.clearInterval(timer);
  }, [expiry, status, refreshChain]);

  const formatSide = (side: OptionSide | null, field: "ltp" | "bid" | "ask" | "volume" | "open_interest") =>
    fmt(side?.[field]);

  return <section className="live-option-chain">
    <div className="live-chain-header terminal-panel">
      <div>
        <span className="eyebrow">DHAN · VERIFIED FULL-DEPTH FEED</span>
        <h2>Live option chain</h2>
        <p className="muted small">ATM-centred strikes are selected from the latest verified index price. Quotes are broker ticks, not delayed samples.</p>
      </div>
      <span className={status === "SUBSCRIBED" ? "feed-state connected" : "feed-state"}><i />{status.replace(/_/g, " ")}</span>
    </div>
    <div className="live-chain-controls terminal-panel">
      <label>Underlying
        <select value={underlying} onChange={event => setUnderlying(event.target.value)}>
          <option value="NIFTY">NIFTY 50</option>
          <option value="BANKNIFTY">BANKNIFTY</option>
        </select>
      </label>
      <label>Expiry
        <select value={expiry} onChange={event => setExpiry(event.target.value)} disabled={!expiries.length}>
          {expiries.map(value => <option key={value} value={value}>{value}</option>)}
        </select>
      </label>
      <div className="live-chain-spot"><span>LIVE SPOT</span><strong>₹{spot}</strong></div>
      <div className="live-chain-spot"><span>STRIKES</span><strong>±5 around ATM</strong></div>
      <div className="live-chain-spot"><span>LAST UPDATE</span><strong>{updated?.toLocaleTimeString("en-IN") ?? "—"}</strong></div>
      <button className="refresh-button" onClick={() => void subscribeChain()} disabled={!expiry || loading}>{loading ? "Subscribing…" : "Subscribe / Retry"}</button>
    </div>
    {error && <div className="notice" role="alert">{error}</div>}
    {!expiries.length && !error && <div className="terminal-panel live-chain-empty">No active canonical option contracts are available for this underlying.</div>}
    {loading && !chain && <div className="terminal-panel live-chain-empty">Requesting verified option subscriptions…</div>}
    {chain && <div className="terminal-panel live-chain-table-wrap">
      <div className="live-chain-table-title"><strong>{underlying} · {expiry}</strong><span>{chain.subscribed_contracts} subscribed contracts</span></div>
      <div className="live-chain-scroll">
        <table className="live-chain-table">
          <thead><tr>
            <th colSpan={5}>CALL OPTIONS (CE)</th><th className="strike-head">STRIKE</th><th colSpan={5}>PUT OPTIONS (PE)</th>
          </tr><tr>
            <th>LTP</th><th>BID</th><th>ASK</th><th>VOL</th><th>OI</th><th className="strike-head">PRICE</th><th>LTP</th><th>BID</th><th>ASK</th><th>VOL</th><th>OI</th>
          </tr></thead>
          <tbody>{chain.strikes.map(row => <tr key={row.strike_price}>
            <td>{formatSide(row.CE, "ltp")}</td><td>{formatSide(row.CE, "bid")}</td><td>{formatSide(row.CE, "ask")}</td><td>{formatSide(row.CE, "volume")}</td><td>{formatSide(row.CE, "open_interest")}</td>
            <td className="strike-cell">{fmt(row.strike_price)}</td>
            <td>{formatSide(row.PE, "ltp")}</td><td>{formatSide(row.PE, "bid")}</td><td>{formatSide(row.PE, "ask")}</td><td>{formatSide(row.PE, "volume")}</td><td>{formatSide(row.PE, "open_interest")}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="footnote">Volume and OI are available from the full-depth feed where supplied by Dhan. Blank cells mean no tick has arrived for that contract yet.</p>
    </div>}
    <div className="safety-panel terminal-panel"><strong>Market data only</strong><p>This screen subscribes to a limited set of verified contracts. It does not place, modify or cancel broker orders. Live order execution remains disabled.</p></div>
  </section>;
}
