import { useEffect, useState } from "react";

type Health = { status: string; service: string; mode?: string };

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/v1/health")
      .then((response) => {
        if (!response.ok) throw new Error(`Backend returned ${response.status}`);
        return response.json() as Promise<Health>;
      })
      .then(setHealth)
      .catch((reason: Error) => setError(reason.message));
  }, []);

  return (
    <main className="shell">
      <header><span className="eyebrow">DEVELOPMENT ENVIRONMENT</span><h1>Indian F&amp;O Algo</h1>
        <p className="muted">Broker-independent research, backtesting and paper-trading platform.</p>
      </header>
      <section className="panel">
        <h2>System status</h2>
        <div className="status-row"><span>Spring Boot API</span>
          <strong className={health ? "up" : error ? "down" : "pending"}>{health?.status ?? (error ? "Unavailable" : "Checking…")}</strong>
        </div>
        <p className="muted small">{error ?? "API health endpoint: /api/v1/health"}</p>
      </section>
      <section className="grid">
        <article className="panel"><span className="eyebrow">PHASE 01</span><h3>Market data</h3><p>Historical data ingestion and validation.</p></article>
        <article className="panel"><span className="eyebrow">PHASE 02</span><h3>Strategy lab</h3><p>Indicators, strategy rules and research.</p></article>
        <article className="panel"><span className="eyebrow">PHASE 03</span><h3>Backtesting</h3><p>Costs, slippage and execution assumptions.</p></article>
      </section>
      <footer>Paper trading first. Live order execution is disabled in this initial scaffold.</footer>
    </main>
  );
}
