import { useEffect, useState } from "react";
import PaperReplayWorkflow from "./PaperReplayWorkflow";
import StrategyPaperBridge from "./StrategyPaperBridge";

type PaperAccountListItem = {
  account_id: string;
  starting_capital: string;
  available_cash: string;
  live_quote_enabled: boolean;
  created_at: string;
};
type Account = {
  account_id: string;
  live_quote_enabled: boolean;
  starting_capital: string;
  available_cash: string;
  realized_pnl_today: string;
  open_risk: string;
  open_positions: number;
  total_orders: number;
};
type Position = {
  position_id: string; contract_id: string; lots: number; quantity: number;
  entry_price: string; stop_loss_price: string; target_price: string;
  open_risk: string; opened_at: string; status: string;
};
type PaperOrder = {
  order_id: string; client_order_id: string; contract_id: string; side: string;
  lots: number; quantity: number; status: string; rejection_reason?: string | null;
  requested_at: string; fill_timestamp?: string | null; fill_price?: string | null;
};
type PositionResponse = { count: number; positions: Position[] };
type OrderResponse = { count: number; orders: PaperOrder[] };
type ExpiryReview = {
  review_id: number; position_id: string; account_id: string; contract_id: string;
  expiry_date: string; status: string; reason: string; created_at: string;
  position_status: string;
};
type ExpiryReviewResponse = { count: number; reviews: ExpiryReview[] };
type PaperTrade = {
  trade_id: string; contract_id: string; side: string; lots: number; quantity: number;
  fill_price: string; costs: string; realized_pnl?: string | null; traded_at: string;
};
type PnlBucket = { date?: string; week?: string; realized_pnl: string };
type PaperPerformance = {
  account_id: string; trade_count: number; trades: PaperTrade[];
  metrics: {
    closed_trades: number; winning_trades: number; losing_trades: number; breakeven_trades: number;
    win_rate_percent: string; total_realized_pnl: string; gross_profit: string; gross_loss: string;
    profit_factor: string | null; average_win: string | null; average_loss: string | null;
    max_drawdown: string; max_drawdown_percent: string; ending_realized_equity: string;
    daily_pnl: PnlBucket[]; weekly_pnl: PnlBucket[];
  };
};


function money(value: string | number | undefined) {
  if (value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }) : "—";
}
function dateTime(value?: string | null) {
  return value ? new Date(value).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—";
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* keep response text */ }
    throw new Error(message);
  }
  return JSON.parse(body) as T;
}

export default function PaperTradingMonitor() {
  const [accountId, setAccountId] = useState("");
  const [paperAccounts, setPaperAccounts] = useState<PaperAccountListItem[]>([]);
  const [accountsLoading, setAccountsLoading] = useState(false);
  const [accountsError, setAccountsError] = useState("");
  const [account, setAccount] = useState<Account | null>(null);
  const [positions, setPositions] = useState<Position[]>([]);
  const [orders, setOrders] = useState<PaperOrder[]>([]);
  const [expiryReviews, setExpiryReviews] = useState<ExpiryReview[]>([]);\n  const [performance, setPerformance] = useState<PaperPerformance | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [quoteToggleLoading, setQuoteToggleLoading] = useState(false);
  const [quoteToggleError, setQuoteToggleError] = useState("");
  const [quoteToggleMessage, setQuoteToggleMessage] = useState("");
  const [newAccountId, setNewAccountId] = useState("");
  const [newStartingCapital, setNewStartingCapital] = useState("100000");
  const [creatingAccount, setCreatingAccount] = useState(false);
  const [createError, setCreateError] = useState("");
  const [createMessage, setCreateMessage] = useState("");

  async function loadAccounts() {
    setAccountsLoading(true);
    setAccountsError("");
    try {
      const result = await request<{ count: number; accounts: PaperAccountListItem[] }>("/api/v1/paper/accounts");
      setPaperAccounts(result.accounts);
    } catch (err) {
      setAccountsError(err instanceof Error ? err.message : "Unable to load paper accounts.");
    } finally {
      setAccountsLoading(false);
    }
  }

  useEffect(() => {
    void loadAccounts();
  }, []);

  async function createAccount() {
    const id = newAccountId.trim();
    const capital = Number(newStartingCapital);
    if (!id) { setCreateError("Enter a unique paper account ID."); return; }
    if (!Number.isFinite(capital) || capital <= 0) {
      setCreateError("Starting capital must be a positive amount.");
      return;
    }
    setCreatingAccount(true);
    setCreateError("");
    setCreateMessage("");
    try {
      await request<Account>("/api/v1/paper/accounts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ account_id: id, starting_capital: capital }),
      });
      setAccountId(id);
      setNewAccountId("");
      setCreateMessage(`Paper account "${id}" is ready with ${money(capital)} starting capital.`);
      await Promise.all([loadAccount(id), loadAccounts()]);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Unable to create paper account.");
    } finally {
      setCreatingAccount(false);
    }
  }

  async function toggleQuoteExecution() {
    if (!account) return;
    const enabled = !account.live_quote_enabled;
    if (enabled && !window.confirm(
      "Enable automatic quote-driven paper fills for this account? This remains paper-only, but fresh Dhan quotes may fill pending paper orders when the global worker is enabled."
    )) return;
    setQuoteToggleLoading(true);
    setQuoteToggleError("");
    setQuoteToggleMessage("");
    try {
      const result = await request<{ account_id: string; live_quote_enabled: boolean }>(
        `/api/v1/paper/accounts/${encodeURIComponent(accountId.trim())}/quote-execution`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled }),
        },
      );
      setAccount(current => current ? { ...current, live_quote_enabled: result.live_quote_enabled } : current);
      setQuoteToggleMessage(enabled
        ? "Quote execution enabled for this paper account. Automatic fills still require the Dhan feed and global worker gate."
        : "Quote execution disabled for this paper account.");
      setUpdatedAt(new Date());
    } catch (err) {
      setQuoteToggleError(err instanceof Error ? err.message : "Unable to update quote execution setting.");
    } finally {
      setQuoteToggleLoading(false);
    }
  }

  async function loadAccount(requestedId = accountId) {
    const id = requestedId.trim();
    if (!id) { setError("Enter your paper account ID to load its ledger."); return; }
    setLoading(true); setError("");
    try {
      const [summary, positionResult, orderResult, expiryReviewResult, performanceResult] = await Promise.all([
        request<Account>(`/api/v1/paper/accounts/${encodeURIComponent(id)}`),
        request<PositionResponse>(`/api/v1/paper/accounts/${encodeURIComponent(id)}/positions?open_only=true`),
        request<OrderResponse>(`/api/v1/paper/accounts/${encodeURIComponent(id)}/orders`),
        request<ExpiryReviewResponse>(`/api/v1/paper/expiry-reviews?account_id=${encodeURIComponent(id)}&open_only=true`),\n        request<PaperPerformance>(`/api/v1/paper/accounts/${encodeURIComponent(id)}/performance`),
      ]);
      setAccount(summary);
      setPositions(positionResult.positions);
      setOrders(orderResult.orders);
      setExpiryReviews(expiryReviewResult.reviews);\n      setPerformance(performanceResult);
      setUpdatedAt(new Date());
    } catch (err) {
      setAccount(null); setPositions([]); setOrders([]); setExpiryReviews([]); setPerformance(null);
      setError(err instanceof Error ? err.message : "Unable to load paper account.");
    } finally { setLoading(false); }
  }

  return (
    <section className="panel paper-panel">
      <div className="panel-heading paper-heading">
        <div><span className="eyebrow">SIMULATED ACCOUNT LEDGER</span><h2>Paper trading monitor</h2></div>
        <span className="muted tiny">Paper-only controls · no broker orders</span>
      </div>
      <div className="paper-account-list-controls">
        <label htmlFor="paper-account-picker">Saved paper accounts</label>
        <select id="paper-account-picker" value={accountId} onChange={event => setAccountId(event.target.value)}>
          <option value="">Choose a paper account</option>
          {paperAccounts.map(item => <option key={item.account_id} value={item.account_id}>
            {item.account_id} · {money(item.available_cash)} available
          </option>)}
        </select>
        <button className="refresh-button secondary-action" onClick={() => void loadAccounts()} disabled={accountsLoading}>
          {accountsLoading ? "Refreshing…" : "Refresh accounts"}
        </button>
      </div>
      {accountsError && <div className="notice paper-error" role="alert">{accountsError}</div>}
      <div className="paper-account-controls">
        <label htmlFor="paper-account-id">Paper account ID</label>
        <input id="paper-account-id" value={accountId} onChange={event => setAccountId(event.target.value)} placeholder="Enter an existing paper account ID" onKeyDown={event => { if (event.key === "Enter") void loadAccount(); }} />
        <button className="refresh-button" onClick={() => void loadAccount()} disabled={loading}>{loading ? "Loading…" : account ? "Refresh account" : "Load account"}</button>
      </div>
      <div className="paper-subsection paper-create-account">
        <div className="panel-heading"><div><span className="eyebrow">ISOLATED SIMULATION</span><h3>Create a paper account</h3></div></div>
        <p className="muted small">Creates a virtual cash ledger only. No broker account, live funds or broker orders are involved.</p>
        <div className="paper-create-controls">
          <label htmlFor="new-paper-account-id">New account ID<input id="new-paper-account-id" value={newAccountId} onChange={event => setNewAccountId(event.target.value)} placeholder="e.g. paper-nifty-research" maxLength={64} /></label>
          <label htmlFor="new-paper-capital">Starting capital (INR)<input id="new-paper-capital" type="number" min="1" step="1000" value={newStartingCapital} onChange={event => setNewStartingCapital(event.target.value)} /></label>
          <button className="refresh-button" onClick={() => void createAccount()} disabled={creatingAccount}>{creatingAccount ? "Creating…" : "Create paper account"}</button>
        </div>
        {createMessage && <p className="muted small" role="status">{createMessage}</p>}
        {createError && <div className="notice paper-error" role="alert">{createError}</div>}
      </div>
      {updatedAt && <p className="muted tiny paper-updated">Last updated {updatedAt.toLocaleTimeString("en-IN")}</p>}
      {error && <div className="notice paper-error" role="alert"><strong>Paper account unavailable</strong><p>{error}</p><p>Enter an existing account ID or create a new isolated paper account below.</p></div>}
      {account ? (
        <>
          <div className="paper-stats">
            <div><span className="eyebrow">STARTING CAPITAL</span><strong>{money(account.starting_capital)}</strong></div>
            <div><span className="eyebrow">AVAILABLE CASH</span><strong>{money(account.available_cash)}</strong></div>
            <div><span className="eyebrow">REALIZED P&amp;L TODAY</span><strong className={Number(account.realized_pnl_today) >= 0 ? "up" : "down"}>{money(account.realized_pnl_today)}</strong></div>
            <div><span className="eyebrow">OPEN RISK</span><strong>{money(account.open_risk)}</strong></div>
            <div><span className="eyebrow">OPEN POSITIONS</span><strong>{account.open_positions}</strong></div>
            <div><span className="eyebrow">TOTAL ORDERS</span><strong>{account.total_orders}</strong></div>
          </div>
          {performance && (
            <div className="paper-subsection paper-performance">
              <div className="panel-heading"><div><span className="eyebrow">CLOSED-TRADE ANALYTICS</span><h3>Paper account performance</h3></div><span className="muted tiny">{performance.metrics.closed_trades} closed trades</span></div>
              <p className="muted small">Realized results use completed SELL ledger rows only. Entry rows are excluded; fees and entry slippage are already reflected in net realized P&amp;L. Drawdown is measured on realized equity from starting capital and excludes open-position mark-to-market.</p>
              <div className="paper-stats">
                <div><span className="eyebrow">TOTAL REALIZED P&amp;L</span><strong className={Number(performance.metrics.total_realized_pnl) >= 0 ? "up" : "down"}>{money(performance.metrics.total_realized_pnl)}</strong></div>
                <div><span className="eyebrow">WIN RATE</span><strong>{Number(performance.metrics.win_rate_percent).toFixed(1)}%</strong></div>
                <div><span className="eyebrow">PROFIT FACTOR</span><strong>{performance.metrics.profit_factor === "INF" ? "∞" : performance.metrics.profit_factor ?? "—"}</strong></div>
                <div><span className="eyebrow">MAX REALIZED DRAWDOWN</span><strong>{money(performance.metrics.max_drawdown)} ({Number(performance.metrics.max_drawdown_percent).toFixed(2)}%)</strong></div>
                <div><span className="eyebrow">AVERAGE WIN</span><strong>{money(performance.metrics.average_win ?? undefined)}</strong></div>
                <div><span className="eyebrow">AVERAGE LOSS</span><strong>{money(performance.metrics.average_loss ?? undefined)}</strong></div>
              </div>
              <div className="paper-performance-grids">
                <div><h4>Daily realized P&amp;L</h4><div className="table-scroll"><table className="data-table paper-table"><thead><tr><th>India date</th><th>Net P&amp;L</th></tr></thead><tbody>
                  {performance.metrics.daily_pnl.map(row => <tr key={row.date}><td>{row.date}</td><td className={Number(row.realized_pnl) >= 0 ? "up" : "down"}>{money(row.realized_pnl)}</td></tr>)}
                  {performance.metrics.daily_pnl.length === 0 && <tr><td colSpan={2} className="empty-cell">No closed trades yet.</td></tr>}
                </tbody></table></div></div>
                <div><h4>Weekly realized P&amp;L</h4><div className="table-scroll"><table className="data-table paper-table"><thead><tr><th>ISO week</th><th>Net P&amp;L</th></tr></thead><tbody>
                  {performance.metrics.weekly_pnl.map(row => <tr key={row.week}><td>{row.week}</td><td className={Number(row.realized_pnl) >= 0 ? "up" : "down"}>{money(row.realized_pnl)}</td></tr>)}
                  {performance.metrics.weekly_pnl.length === 0 && <tr><td colSpan={2} className="empty-cell">No closed trades yet.</td></tr>}
                </tbody></table></div></div>
              </div>
              <h4>Trade history</h4>
              <div className="table-scroll"><table className="data-table paper-table"><thead><tr><th>Time</th><th>Contract</th><th>Side</th><th>Lots</th><th>Fill</th><th>Costs</th><th>Realized P&amp;L</th></tr></thead><tbody>
                {performance.trades.map(trade => <tr key={trade.trade_id}><td>{dateTime(trade.traded_at)}</td><td>{trade.contract_id}</td><td>{trade.side}</td><td>{trade.lots}</td><td>{money(trade.fill_price)}</td><td>{money(trade.costs)}</td><td className={trade.realized_pnl == null ? "" : Number(trade.realized_pnl) >= 0 ? "up" : "down"}>{trade.realized_pnl == null ? "—" : money(trade.realized_pnl)}</td></tr>)}
                {performance.trades.length === 0 && <tr><td colSpan={7} className="empty-cell">No paper trades recorded for this account.</td></tr>}
              </tbody></table></div>
            </div>
          )}
          <div className="paper-subsection quote-execution-settings">
            <div className="panel-heading">
              <div><span className="eyebrow">LIVE-DATA PAPER MODE</span><h3>Quote-driven paper execution</h3></div>
              <span className={`paper-order-status ${account.live_quote_enabled ? "filled" : "pending"}`}>
                {account.live_quote_enabled ? "ACCOUNT ENABLED" : "ACCOUNT DISABLED"}
              </span>
            </div>
            <p className="muted small">This is an account-level opt-in only. Automatic paper fills also require an active Dhan Data API feed and the server-side <code>DHAN_PAPER_QUOTE_EXECUTION_AUTO_START</code> setting. No broker orders are sent.</p>
            <button className="refresh-button secondary-action" onClick={() => void toggleQuoteExecution()} disabled={quoteToggleLoading}>
              {quoteToggleLoading ? "Updating…" : account.live_quote_enabled ? "Disable quote execution" : "Enable quote execution"}
            </button>
            {quoteToggleMessage && <p className="muted small" role="status">{quoteToggleMessage}</p>}
            {quoteToggleError && <div className="notice paper-error" role="alert">{quoteToggleError}</div>}
          </div>
          <PaperReplayWorkflow accountId={accountId.trim()} onRefresh={() => void loadAccount()} />
          <StrategyPaperBridge accountId={accountId.trim()} onRefresh={() => void loadAccount()} positions={positions} pendingExitContractIds={orders.filter(order => order.side === "SELL" && order.status === "PENDING").map(order => order.contract_id)} />
          <div className="paper-subsection">
            <div className="panel-heading"><div><span className="eyebrow">EXPIRY RISK CONTROL</span><h3>Expired-position reviews</h3></div><span className="muted tiny">{expiryReviews.length} require review</span></div>
            <p className="muted small">Open positions that remain after their option expiry are flagged here. They are not automatically closed or settled.</p>
            <div className="table-scroll">
              <table className="data-table paper-table">
                <thead><tr><th>Contract</th><th>Expiry date</th><th>Review created</th><th>Position status</th><th>Review status</th></tr></thead>
                <tbody>{expiryReviews.map(review => <tr key={review.review_id}>
                  <td>{review.contract_id}</td><td>{review.expiry_date}</td><td>{dateTime(review.created_at)}</td>
                  <td>{review.position_status}</td><td><span className="paper-order-status pending">{review.status}</span></td>
                </tr>)}
                {expiryReviews.length === 0 && <tr><td colSpan={5} className="empty-cell">No expired open positions require review.</td></tr>}</tbody>
              </table>
            </div>
          </div>
          <div className="paper-subsection">
            <div className="panel-heading"><div><span className="eyebrow">CURRENT EXPOSURE</span><h3>Open positions</h3></div><span className="muted tiny">{positions.length} open</span></div>
            <div className="table-scroll">
              <table className="data-table paper-table">
                <thead><tr><th>Contract</th><th>Lots</th><th>Qty</th><th>Entry</th><th>Stop loss</th><th>Target</th><th>Open risk</th><th>Opened</th></tr></thead>
                <tbody>{positions.map(position => <tr key={position.position_id}>
                  <td>{position.contract_id}</td><td>{position.lots}</td><td>{position.quantity}</td>
                  <td>{money(position.entry_price)}</td><td>{money(position.stop_loss_price)}</td><td>{money(position.target_price)}</td><td>{money(position.open_risk)}</td><td>{dateTime(position.opened_at)}</td>
                </tr>)}
                {positions.length === 0 && <tr><td colSpan={8} className="empty-cell">No open paper positions.</td></tr>}</tbody>
              </table>
            </div>
          </div>
          <div className="paper-subsection">
            <div className="panel-heading"><div><span className="eyebrow">SIMULATION LEDGER</span><h3>Order history</h3></div><span className="muted tiny">{orders.length} orders</span></div>
            <div className="table-scroll">
              <table className="data-table paper-table">
                <thead><tr><th>Requested</th><th>Contract</th><th>Side</th><th>Lots</th><th>Quantity</th><th>Status</th><th>Fill price</th><th>Fill time / reason</th></tr></thead>
                <tbody>{orders.map(order => <tr key={order.order_id}>
                  <td>{dateTime(order.requested_at)}</td><td>{order.contract_id}</td><td>{order.side}</td><td>{order.lots}</td><td>{order.quantity}</td>
                  <td><span className={`paper-order-status ${order.status.toLowerCase()}`}>{order.status}</span></td>
                  <td>{money(order.fill_price ?? undefined)}</td><td>{order.fill_timestamp ? dateTime(order.fill_timestamp) : order.rejection_reason ?? "—"}</td>
                </tr>)}
                {orders.length === 0 && <tr><td colSpan={8} className="empty-cell">No paper orders recorded for this account.</td></tr>}</tbody>
              </table>
            </div>
          </div>
          <p className="muted footnote">Account summary reports realized P&amp;L for the current India trading date. Open-position unrealized P&amp;L is not provided by the current API and is intentionally not estimated here.</p>
        </>
      ) : !error ? <p className="paper-empty muted">Load an existing paper account to inspect balances, open positions and simulated order history.</p> : null}
      <p className="paper-safety"><strong>Safety:</strong> This screen can create an isolated paper account, change its quote-execution opt-in and read the simulated ledger. It does not submit broker orders or connect to a broker trading endpoint.</p>
    </section>
  );
}
