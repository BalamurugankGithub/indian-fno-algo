import { useCallback, useEffect, useState } from "react";
import IndexChartWorkspace from "./IndexChartWorkspace";
import MarketWatchWorkspace from "./MarketWatchWorkspace";
import LiveOptionChain from "./LiveOptionChain";
import PaperTradingMonitor from "./PaperTradingMonitor";
import StrategySignalWorkbench from "./StrategySignalWorkbench";
import ConfluenceStrategyWorkbench from "./ConfluenceStrategyWorkbench";
import OptionContractSelector from "./OptionContractSelector";
import DhanIndexMappingReview from "./DhanIndexMappingReview";
import type { AppTheme } from "./marketHeadline";

type Health = { status: string; service: string; mode?: string };
type Provider = {
  provider_id: string;
  enabled: boolean;
  readiness: string;
  credentials_ready: boolean;
  can_connect: boolean;
  live_connection_implemented: boolean;
  feed?: { paper_quote_execution?: { status: string; seen_quotes?: number; processed_account_quotes?: number; filled_orders?: number; waiting_orders?: number; rejected_orders?: number } };
};
type ProviderStatus = { providers: Provider[]; live_order_execution: string };
type Underlying = { symbol: string; display_name: string; exchange: string; enabled: boolean };
type Universe = { schema_version: number; underlyings: Underlying[] };

const navigation = [
  { id: "dashboard", label: "Dashboard", icon: "▦", group: "WORKSPACE" },
  { id: "market", label: "Market Watch", icon: "◷", group: "WORKSPACE" },
  { id: "options", label: "Option Chain", icon: "⌁", group: "WORKSPACE" },
  { id: "strategy", label: "Strategy Builder", icon: "◇", group: "RESEARCH" },
  { id: "backtesting", label: "Backtesting", icon: "↗", group: "RESEARCH" },
  { id: "paper", label: "Paper Trading", icon: "▶", group: "TRADING" },
  { id: "positions", label: "Positions & Orders", icon: "▤", group: "TRADING" },
  { id: "trades", label: "Trade Book & Analytics", icon: "▥", group: "TRADING" },
  { id: "risk", label: "Risk Management", icon: "⬡", group: "CONTROL" },
  { id: "contracts", label: "Instruments & Contracts", icon: "⌗", group: "CONTROL" },
  { id: "broker", label: "Broker & Market Data", icon: "⌁", group: "CONTROL" },
  { id: "settings", label: "Settings & Monitoring", icon: "⚙", group: "CONTROL" },
] as const;

type PageId = typeof navigation[number]["id"];

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return response.json() as Promise<T>;
}

function StatusValue({ value, good = false }: { value: string; good?: boolean }) {
  return <strong className={good ? "up" : "neutral"}>{value.replace(/_/g, " ")}</strong>;
}

function ComingSoon({ title, description }: { title: string; description: string }) {
  return <section className="terminal-panel coming-soon">
    <span className="eyebrow">MODULE FOUNDATION</span>
    <h2>{title}</h2>
    <p>{description}</p>
    <div className="module-note"><strong>Not connected yet</strong><span>This screen is reserved in the navigation. We will connect it to verified backend data and workflows before calling it functional.</span></div>
  </section>;
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [providers, setProviders] = useState<ProviderStatus | null>(null);
  const [universe, setUniverse] = useState<Universe | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [activePage, setActivePage] = useState<PageId>("dashboard");
  const [niftyChartOpen, setNiftyChartOpen] = useState(false);
  const [theme, setTheme] = useState<AppTheme>(() => {
    const saved = window.localStorage.getItem("indian-fno-theme");
    return saved === "light" || saved === "midnight" ? saved : "dark";
  });

  useEffect(() => {
    window.localStorage.setItem("indian-fno-theme", theme);
  }, [theme]);

  const refresh = useCallback(async () => {
    setLoading(true);
    const [healthResult, providerResult, universeResult] = await Promise.allSettled([
      getJson<Health>("/api/v1/health"),
      getJson<ProviderStatus>("/api/v1/providers/status"),
      getJson<Universe>("/api/v1/universe/underlyings"),
    ]);
    const nextErrors: string[] = [];
    if (healthResult.status === "fulfilled") setHealth(healthResult.value);
    else nextErrors.push(`API health: ${healthResult.reason instanceof Error ? healthResult.reason.message : "request failed"}`);
    if (providerResult.status === "fulfilled") setProviders(providerResult.value);
    else nextErrors.push(`Provider status: ${providerResult.reason instanceof Error ? providerResult.reason.message : "request failed"}`);
    if (universeResult.status === "fulfilled") setUniverse(universeResult.value);
    else nextErrors.push(`Instrument universe: ${universeResult.reason instanceof Error ? universeResult.reason.message : "request failed"}`);
    setErrors(nextErrors);
    setLastUpdated(new Date());
    setLoading(false);
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const enabledCount = universe?.underlyings.filter((item) => item.enabled).length ?? 0;
  const active = navigation.find((item) => item.id === activePage)!;
  const dhan = providers?.providers.find((provider) => provider.provider_id === "DHAN");

  function renderPage() {
    switch (activePage) {
      case "dashboard":
        return <>
          {errors.length > 0 && <section className="notice" role="alert"><strong>Some dashboard data could not be loaded.</strong>{errors.map((error) => <p key={error}>{error}</p>)}</section>}
          <section className="welcome-row"><div><span className="eyebrow">TRADING CONTROL CENTRE</span><h2>Market overview</h2><p className="muted">Your research, market-data and paper-trading workspace.</p></div><button className="refresh-button" onClick={() => void refresh()} disabled={loading}>{loading ? "Refreshing…" : "Refresh status"}</button></section>
          <section className="overview-grid">
            <article className="terminal-panel metric-card"><span className="eyebrow">BACKEND API</span><div className="metric-value"><span className={health?.status === "UP" ? "status-dot good" : "status-dot"} />{health?.status ?? (loading ? "Checking" : "Unavailable")}</div><p className="muted small">{health?.service ?? "Backend health endpoint"}</p></article>
            <article className="terminal-panel metric-card"><span className="eyebrow">ENABLED UNDERLYINGS</span><div className="metric-value">{universe ? enabledCount : "—"}</div><p className="muted small">Configured instruments</p></article>
            <article className="terminal-panel metric-card"><span className="eyebrow">LIVE ORDER EXECUTION</span><div className="metric-value disabled-value">{providers?.live_order_execution?.replace(/_/g, " ") ?? "—"}</div><p className="muted small">Intentionally disabled</p></article>
            <article className="terminal-panel metric-card"><span className="eyebrow">DHAN ADAPTER</span><div className="metric-value compact-value">{dhan?.readiness?.replace(/_/g, " ") ?? "Unknown"}</div><p className="muted small">Readiness is not proof of an active feed.</p></article>
          </section>
          <section className="dashboard-columns">
            <article className="terminal-panel"><div className="panel-heading"><div><span className="eyebrow">MARKET ACCESS</span><h3>Provider readiness</h3></div></div>
              {providers?.providers.length ? providers.providers.map((provider) => <div className="data-row" key={provider.provider_id}><div><strong>{provider.provider_id.replace(/_/g, " ")}</strong><p className="muted small">{provider.enabled ? "Enabled in configuration" : "Not enabled"}</p></div><div className="row-status"><StatusValue value={provider.readiness} good={provider.can_connect} /><span className="muted tiny">{provider.can_connect ? "Connection available" : provider.credentials_ready ? "Adapter not connected" : "Credentials / setup pending"}</span></div></div>) : <p className="muted">Provider information unavailable.</p>}
              <p className="footnote">Configuration readiness does not mean a live market-data stream is connected.</p>
            </article>
            <article className="terminal-panel"><div className="panel-heading"><div><span className="eyebrow">CONFIGURATION</span><h3>Instrument universe</h3></div></div>
              {universe?.underlyings.length ? universe.underlyings.map((item) => <div className="data-row" key={`${item.exchange}:${item.symbol}`}><div><strong>{item.symbol}</strong><p className="muted small">{item.display_name} · {item.exchange}</p></div><StatusValue value={item.enabled ? "ENABLED" : "DISABLED"} good={item.enabled} /></div>) : <p className="muted">Instrument configuration unavailable.</p>}
            </article>
          </section>
          <section className="terminal-panel safety-panel"><span className="eyebrow">SAFETY BOUNDARY</span><strong>Research and simulation only</strong><p>Real market data may be consumed when the Dhan feed is verified and connected. Paper orders are simulated. Live broker order execution remains disabled.</p></section>
        </>;
      case "market": return niftyChartOpen
        ? <IndexChartWorkspace selectedInstrumentId="NSE:NIFTY:INDEX" theme={theme} onBack={() => setNiftyChartOpen(false)} />
        : <MarketWatchWorkspace onOpenChart={() => { setNiftyChartOpen(true); }} />;
      case "options": return <><LiveOptionChain /><OptionContractSelector /></>;
      case "strategy": return <><StrategySignalWorkbench /><ConfluenceStrategyWorkbench /></>;
      case "backtesting": return <><ConfluenceStrategyWorkbench /><ComingSoon title="Dedicated backtesting workspace" description="A unified backtest history, saved runs, comparison reports and export workflow will be added here. Existing strategy workbench backtest controls remain available above." /></>;
      case "paper": return <PaperTradingMonitor />;
      case "positions": return <><PaperTradingMonitor /><ComingSoon title="Dedicated positions and orders" description="This view will separate open positions, order lifecycle, fills and live mark-to-market from the paper account overview." /></>;
      case "trades": return <ComingSoon title="Trade book & analytics" description="A searchable trade ledger with strategy-wise, daily and monthly performance, drawdown and downloadable reports." />;
      case "risk": return <ComingSoon title="Risk management" description="Central risk limits for daily loss, trade count, position sizing, per-trade exposure and paper-trading kill switch." />;
      case "contracts": return <><DhanIndexMappingReview /><OptionContractSelector /><ComingSoon title="Instrument and contract administration" description="Underlying registry, expiry lifecycle, lot-size and tick-size validation, and verified provider mappings." /></>;
      case "broker": return <ComingSoon title="Broker & market data" description="Dhan authentication readiness, subscription state, WebSocket health, accepted ticks, reconnects and last-message timestamps. No credentials are displayed here." />;
      case "settings": return <><section className="terminal-panel app-settings-panel"><span className="eyebrow">APPEARANCE</span><h2>Application theme</h2><p className="muted small">Choose a colour theme for the full trading terminal. Your choice is saved in this browser and applied to the chart, sidebar, panels, tables and controls.</p><div className="theme-choice-grid">{([{id:"dark",name:"Dark",description:"Trading terminal dark navy"},{id:"light",name:"Light",description:"Bright neutral workspace"},{id:"midnight",name:"Midnight",description:"Deep indigo with cool accents"}] as const).map(option => <button key={option.id} className={theme === option.id ? "theme-choice active" : "theme-choice"} onClick={() => setTheme(option.id)} aria-pressed={theme === option.id}><span className={"theme-swatch " + option.id} /><strong>{option.name}</strong><small>{option.description}</small>{theme === option.id && <em>Selected</em>}</button>)}</div></section><ComingSoon title="System monitoring" description="Service health, structured logs and audit events will be connected here." /></>;
    }
  }

  return <div className="terminal-shell" data-theme={theme}>
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark">F</div><div><strong>INDIAN F&amp;O</strong><span>ALGO TERMINAL</span></div></div>
      <div className="sidebar-status"><span className={health?.status === "UP" ? "status-dot good" : "status-dot"} />API {health?.status ?? "CHECKING"}</div>
      {(["WORKSPACE", "RESEARCH", "TRADING", "CONTROL"] as const).map((group) => <div className="nav-group" key={group}><span className="nav-label">{group}</span>{navigation.filter((item) => item.group === group).map((item) => <button key={item.id} className={activePage === item.id ? "nav-item active" : "nav-item"} onClick={() => { setActivePage(item.id); setNiftyChartOpen(false); }}><span className="nav-icon">{item.icon}</span><span>{item.label}</span></button>)}</div>)}
      <div className="sidebar-footer"><span className="status-dot" />PAPER MODE ONLY<strong>LIVE ORDERS DISABLED</strong></div>
    </aside>
    <main className="terminal-main">
      <header className="terminal-topbar"><div className="mobile-brand">INDIAN F&amp;O <span>ALGO</span></div><div className="breadcrumb">Workspace <span>/</span> {active.label}</div><div className="topbar-meta"><span className="market-pill"><i /> MARKET DATA STATUS: VERIFYING</span><span className="updated-label">{lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : "Waiting for API"}</span></div></header>
      <div className="page-content"><div className="page-title"><div><span className="eyebrow">{active.group} MODULE</span><h1>{active.label}</h1></div><span className="page-index">{String(navigation.findIndex((item) => item.id === activePage) + 1).padStart(2, "0")} <span>/ {navigation.length}</span></span></div>{renderPage()}</div>
      <footer className="terminal-footer"><span>INDIAN F&amp;O ALGO</span><span>SIMULATION ENVIRONMENT · LIVE ORDER EXECUTION DISABLED</span></footer>
    </main>
  </div>;
}
