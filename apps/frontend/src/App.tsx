import { useCallback, useEffect, useState } from "react";
import MarketDataExplorer from "./MarketDataExplorer";
import PaperTradingMonitor from "./PaperTradingMonitor";
import StrategySignalWorkbench from "./StrategySignalWorkbench";
import ConfluenceStrategyWorkbench from "./ConfluenceStrategyWorkbench";
import OptionContractSelector from "./OptionContractSelector";

type Health = { status: string; service: string; mode?: string };
type Provider = {
  provider_id: string;
  enabled: boolean;
  readiness: string;
  credentials_ready: boolean;
  can_connect: boolean;
  live_connection_implemented: boolean;
  feed?: {
    paper_quote_execution?: {
      status: string;
      seen_quotes?: number;
      processed_account_quotes?: number;
      filled_orders?: number;
      waiting_orders?: number;
      rejected_orders?: number;
    };
  };
};
type ProviderStatus = { providers: Provider[]; live_order_execution: string };
type Underlying = { symbol: string; display_name: string; exchange: string; enabled: boolean };
type Universe = { schema_version: number; underlyings: Underlying[] };

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return response.json() as Promise<T>;
}

function StatusValue({ value, good = false }: { value: string; good?: boolean }) {
  return <strong className={good ? "up" : "neutral"}>{value.replace(/_/g, " ")}</strong>;
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [providers, setProviders] = useState<ProviderStatus | null>(null);
  const [universe, setUniverse] = useState<Universe | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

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

  return (
    <main className="shell">
      <header className="topbar">
        <div>
          <span className="eyebrow">RESEARCH &amp; PAPER-TRADING WORKSPACE</span>
          <h1>Indian F&amp;O Algo</h1>
          <p className="muted">Broker-independent market research, backtesting and controlled paper trading.</p>
        </div>
        <button className="refresh-button" onClick={() => void refresh()} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh status"}
        </button>
      </header>

      {errors.length > 0 && (
        <section className="notice" role="alert">
          <strong>Some dashboard data could not be loaded.</strong>
          {errors.map((error) => <p key={error}>{error}</p>)}
        </section>
      )}

      <section className="section-heading">
        <div><span className="eyebrow">LIVE ENVIRONMENT CHECK</span><h2>System overview</h2></div>
        <span className="muted small">{lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : "Waiting for API…"}</span>
      </section>

      <section className="overview-grid">
        <article className="panel metric-card">
          <span className="eyebrow">SPRING BOOT API</span>
          <div className="metric-value"><span className={health?.status === "UP" ? "status-dot good" : "status-dot"} />{health?.status ?? (loading ? "Checking" : "Unavailable")}</div>
          <p className="muted small">{health?.service ?? "Backend health endpoint"}</p>
        </article>
        <article className="panel metric-card">
          <span className="eyebrow">ENABLED UNDERLYINGS</span>
          <div className="metric-value">{universe ? enabledCount : "—"}</div>
          <p className="muted small">Configured instruments available to the platform</p>
        </article>
        <article className="panel metric-card">
          <span className="eyebrow">LIVE ORDER EXECUTION</span>
          <div className="metric-value disabled-value">{providers?.live_order_execution?.replace(/_/g, " ") ?? "—"}</div>
          <p className="muted small">Intentionally disabled in this release</p>
        </article>
      </section>

      <section className="content-grid">
        <article className="panel">
          <div className="panel-heading"><div><span className="eyebrow">MARKET ACCESS</span><h2>Provider readiness</h2></div></div>
          {providers?.providers.length ? providers.providers.map((provider) => (
            <div className="data-row" key={provider.provider_id}>
              <div><strong>{provider.provider_id.replace(/_/g, " ")}</strong><p className="muted small">{provider.enabled ? "Enabled in configuration" : "Not enabled"}</p></div>
              <div className="row-status"><StatusValue value={provider.readiness} good={provider.can_connect} /><span className="muted tiny">{provider.can_connect ? "Connection available" : provider.credentials_ready ? "Adapter not connected" : "Credentials / setup pending"}</span>{provider.provider_id === "DHAN" && provider.feed?.paper_quote_execution && <span className="muted tiny">Paper quote worker: {provider.feed.paper_quote_execution.status.replace(/_/g, " ")} · {provider.feed.paper_quote_execution.filled_orders ?? 0} fills</span>}</div>
            </div>
          )) : <p className="muted">Provider information is unavailable.</p>}
          <p className="muted footnote">Readiness is configuration metadata; it does not mean a live market-data stream is connected.</p>
        </article>

        <article className="panel">
          <div className="panel-heading"><div><span className="eyebrow">CONFIGURATION</span><h2>Instrument universe</h2></div></div>
          {universe?.underlyings.length ? universe.underlyings.map((item) => (
            <div className="data-row" key={`${item.exchange}:${item.symbol}`}>
              <div><strong>{item.symbol}</strong><p className="muted small">{item.display_name} · {item.exchange}</p></div>
              <StatusValue value={item.enabled ? "ENABLED" : "DISABLED"} good={item.enabled} />
            </div>
          )) : <p className="muted">Instrument configuration is unavailable.</p>}
          <p className="muted footnote">The universe is configuration-driven. Additional underlyings can be enabled without coupling strategy logic to a broker.</p>
        </article>
      </section>

      <section className="section-heading roadmap-heading">
        <div><span className="eyebrow">PLATFORM MODULES</span><h2>Research workflow</h2></div>
      </section>
      <section className="module-grid">
        <article className="panel module-card"><span className="module-number">01</span><h3>Market data</h3><p>CSV validation, historical candle storage and data-quality checks.</p><span className="module-state">API available</span></article>
        <article className="panel module-card"><span className="module-number">02</span><h3>Indicators &amp; signals</h3><p>EMA, RSI, ATR, session VWAP and configurable multi-timeframe confluence signals.</p><span className="module-state">API available</span></article>
        <article className="panel module-card"><span className="module-number">03</span><h3>Backtesting</h3><p>Historical simulation with next-candle fills, configurable costs and slippage.</p><span className="module-state">API available</span></article>
        <article className="panel module-card"><span className="module-number">04</span><h3>Paper trading</h3><p>Simulated orders, risk checks and a persistent trade ledger. No broker orders.</p><span className="module-state">API available</span></article>
      </section>

      <section className="roadmap-heading"><MarketDataExplorer /></section>
      <section className="roadmap-heading"><StrategySignalWorkbench /></section>
      <section className="roadmap-heading"><ConfluenceStrategyWorkbench /></section>
      <section className="roadmap-heading"><OptionContractSelector /></section>
      <section className="roadmap-heading"><PaperTradingMonitor /></section>

      <footer><strong>Safety boundary</strong><span>Research and simulation only. Live broker order execution remains disabled.</span></footer>
    </main>
  );
}
