import { useCallback, useEffect, useMemo, useState } from "react";

type Quote = { timestamp: string; received_at?: string | null; last_price: string; open?: string | null; high?: string | null; low?: string | null; close?: string | null; cumulative_volume?: number | null };
type IndexQuote = { instrument_id: string; symbol: string; display_name: string; exchange: string; quote: Quote | null };
type QuoteResponse = { provider_id: string; feed_status: string; accepted_ticks: number; connection_count: number; last_message_at?: string | null; quotes: IndexQuote[] };
type Candle = { instrument_id: string; interval: string; timestamp: string; open: string; high: string; low: string; close: string; volume: number; source: string };
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[] };
type ChartMode = "candles" | "line";
const intervals = ["1m", "3m", "5m", "15m", "30m", "1h", "1d"] as const;
const rangeDays: Record<string, number> = { "1m": 1, "3m": 2, "5m": 5, "15m": 10, "30m": 20, "1h": 45, "1d": 365 };
const fmt = (value: string | number | null | undefined, digits = 2) => value === null || value === undefined || value === "" || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const ageMs = (q: Quote | null) => q ? Math.max(0, Date.now() - new Date(q.received_at || q.timestamp).getTime()) : null;

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  const body = await response.text();
  if (!response.ok) {
    let detail = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); detail = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* keep response text */ }
    throw new Error(detail);
  }
  return JSON.parse(body) as T;
}

function localRange(days: number) {
  const end = new Date();
  const start = new Date(end.getTime() - days * 86400000);
  return { start: start.toISOString(), end: end.toISOString() };
}

function PriceChart({ candles, mode, zoom }: { candles: Candle[]; mode: ChartMode; zoom: number }) {
  const width = Math.max(900, candles.length * (mode === "candles" ? 12 : 4) * zoom);
  const height = 340;
  const left = 12, right = width - 12, top = 18, bottom = 278;
  const values = candles.flatMap(c => [Number(c.high), Number(c.low)]).filter(Number.isFinite);
  const min = Math.min(...values), max = Math.max(...values);
  const pad = Math.max((max - min) * 0.08, max * 0.0005, 0.05);
  const lo = min - pad, hi = max + pad;
  const y = (v: number) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
  const slot = (right - left) / Math.max(candles.length, 1);
  const candleWidth = Math.max(3, Math.min(9, slot * 0.62));
  const path = candles.map((c, i) => `${i ? "L" : "M"} ${left + slot * (i + .5)} ${y(Number(c.close))}`).join(" ");
  const ticks = [0, 1, 2, 3, 4].map(i => hi - (hi - lo) * i / 4);
  const labelEvery = Math.max(1, Math.ceil(candles.length / 7));
  return <div className="index-chart-scroll"><svg className="index-price-svg" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={mode === "candles" ? "OHLC candlestick price chart" : "Closing price line chart"}>
    {ticks.map((v, i) => <g key={i}><line x1={left} x2={right} y1={y(v)} y2={y(v)} stroke="#263b55" strokeDasharray="3 5" /><text x={right - 3} y={y(v) - 5} fill="#8298b6" fontSize="11" textAnchor="end">{fmt(v)}</text></g>)}
    {mode === "line" ? <path d={path} fill="none" stroke="#65b7ff" strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" /> : candles.map((c, i) => {
      const x = left + slot * (i + .5), o = Number(c.open), h = Number(c.high), l = Number(c.low), close = Number(c.close), up = close >= o;
      const color = up ? "#39c99a" : "#ff737d";
      const bodyY = Math.min(y(o), y(close)), bodyH = Math.max(1.5, Math.abs(y(o) - y(close)));
      return <g key={c.timestamp}><title>{new Date(c.timestamp).toLocaleString("en-IN")} · O {fmt(o)} H {fmt(h)} L {fmt(l)} C {fmt(close)} · Vol {fmt(c.volume, 0)}</title><line x1={x} x2={x} y1={y(h)} y2={y(l)} stroke={color} strokeWidth="1.3" /><rect x={x - candleWidth / 2} y={bodyY} width={candleWidth} height={bodyH} fill={color} stroke={color} /></g>;
    })}
    {candles.map((c, i) => i % labelEvery === 0 ? <text key={c.timestamp} x={left + slot * (i + .5)} y="302" fill="#8298b6" fontSize="10" textAnchor="middle">{new Date(c.timestamp).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })} {new Date(c.timestamp).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</text> : null)}
    <text x={left} y="330" fill="#6f86a5" fontSize="10">{candles.length} bars · Hover candles for OHLCV</text>
  </svg></div>;
}

export default function IndexChartWorkspace() {
  const [quotes, setQuotes] = useState<QuoteResponse | null>(null);
  const [selectedId, setSelectedId] = useState("NSE:NIFTY:INDEX");
  const [interval, setInterval] = useState<(typeof intervals)[number]>("5m");
  const [mode, setMode] = useState<ChartMode>("candles");
  const [zoom, setZoom] = useState(1);
  const [range, setRange] = useState("5d");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [quoteError, setQuoteError] = useState("");
  const [chartError, setChartError] = useState("");
  const [chartLoading, setChartLoading] = useState(false);
  const [chartUpdated, setChartUpdated] = useState<Date | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const selected = quotes?.quotes.find(q => q.instrument_id === selectedId) ?? quotes?.quotes[0] ?? null;
  const instrumentId = selected?.instrument_id ?? selectedId;
  const selectedQuote = selected?.quote ?? null;
  const age = ageMs(selectedQuote);
  const live = quotes?.feed_status === "CONNECTED" && age !== null && age <= 5000;
  const latest = candles[candles.length - 1] ?? null;
  const change = selectedQuote?.close && Number(selectedQuote.close) > 0 ? Number(selectedQuote.last_price) - Number(selectedQuote.close) : null;
  const changePct = change !== null ? change / Number(selectedQuote?.close) * 100 : null;

  const refreshQuotes = useCallback(async () => {
    try { setQuotes(await getJson<QuoteResponse>("/api/v1/market-data/quotes")); setQuoteError(""); }
    catch (e) { setQuoteError(e instanceof Error ? e.message : "Unable to load index quotes"); }
  }, []);

  const loadCandles = useCallback(async () => {
    if (!instrumentId) return;
    setChartLoading(true); setChartError("");
    try {
      const days = range === "1d" ? 1 : range === "2d" ? 2 : range === "5d" ? 5 : range === "1mo" ? 30 : range === "3mo" ? 90 : rangeDays[interval];
      const { start, end } = localRange(days);
      const params = new URLSearchParams({ instrument_id: instrumentId, interval, start, end, limit: "5000" });
      const result = await getJson<CandleResponse>(`/api/v1/market-data/history?${params.toString()}`);
      setCandles(result.candles);
      setChartUpdated(new Date());
      if (!result.candles.length) setChartError("Dhan returned no historical candles for this selection. Check the selected timeframe, verified index mapping and Dhan Data API access. No sample prices are shown.");
    } catch (e) { setCandles([]); setChartError(e instanceof Error ? e.message : "Unable to load candles"); }
    finally { setChartLoading(false); }
  }, [instrumentId, interval, range]);

  useEffect(() => { void refreshQuotes(); const timer = window.setInterval(() => void refreshQuotes(), 2000); return () => window.clearInterval(timer); }, [refreshQuotes]);
  useEffect(() => { void loadCandles(); }, [loadCandles]);

  const changeInstrument = (id: string) => { setSelectedId(id); setCandles([]); };
  const onRefresh = async () => { setRefreshing(true); await Promise.all([refreshQuotes(), loadCandles()]); setRefreshing(false); };
  const lastBar = useMemo(() => latest ? new Date(latest.timestamp).toLocaleString("en-IN") : "—", [latest]);

  return <section className="index-terminal-workspace">
    <div className="index-workspace-heading"><div><span className="eyebrow">NSE · INDEX MARKET WATCH</span><h2>Indices</h2><p className="muted small">Select an index to open its interactive price chart. Quotes refresh automatically.</p></div><div className="index-feed-meta"><span className={quotes?.feed_status === "CONNECTED" ? "feed-state connected" : "feed-state"}><i />{quotes?.feed_status?.replace(/_/g, " ") ?? "CHECKING FEED"}</span><button className="refresh-button" onClick={() => void onRefresh()} disabled={refreshing}>{refreshing ? "Refreshing…" : "Refresh"}</button></div></div>
    {quoteError && <div className="notice" role="alert">{quoteError}</div>}
    <div className="index-quote-grid">{(quotes?.quotes ?? []).map(item => {
      const q = item.quote, qAge = ageMs(q), isLive = quotes?.feed_status === "CONNECTED" && qAge !== null && qAge <= 5000;
      const diff = q?.close && Number(q.close) > 0 ? Number(q.last_price) - Number(q.close) : null;
      const pct = diff !== null ? diff / Number(q?.close) * 100 : null;
      return <button type="button" key={item.instrument_id} onClick={() => changeInstrument(item.instrument_id)} className={`terminal-panel index-quote-card ${instrumentId === item.instrument_id ? "selected" : ""}`} aria-pressed={instrumentId === item.instrument_id}>
        <span className="index-quote-top"><span><span className="eyebrow">{item.exchange} INDEX</span><strong>{item.display_name || item.symbol}</strong></span><span className={isLive ? "quote-state live" : "quote-state"}><i />{isLive ? "LIVE" : q ? "STALE" : "NO TICK"}</span></span>
        <span className="index-quote-price">{q ? `₹${fmt(q.last_price)}` : "—"}</span>
        <span className={diff !== null && diff >= 0 ? "live-change up" : "live-change down"}>{diff === null ? "Change unavailable" : `${diff >= 0 ? "+" : ""}${fmt(diff)} (${pct! >= 0 ? "+" : ""}${fmt(pct!)}%)`}</span>
        <span className="index-quote-footer">O {fmt(q?.open)} · H {fmt(q?.high)} · L {fmt(q?.low)} · Prev C {fmt(q?.close)}</span>
      </button>;
    })}{!quotes?.quotes.length && <div className="terminal-panel live-empty">Waiting for configured index quotes…</div>}</div>

    <div className="terminal-panel index-chart-panel">
      <div className="index-chart-heading"><div><span className="eyebrow">PRICE CHART · {selected?.exchange ?? "NSE"}</span><h2>{selected?.display_name ?? "NIFTY 50"} <span className="chart-instrument">{instrumentId}</span></h2><div className="index-chart-price-row"><strong>{selectedQuote ? `₹${fmt(selectedQuote.last_price)}` : "—"}</strong><span className={change !== null && change >= 0 ? "up" : "down"}>{change === null ? "Live change unavailable" : `${change >= 0 ? "+" : ""}${fmt(change)} (${changePct! >= 0 ? "+" : ""}${fmt(changePct!)}%)`}</span></div></div>
        <span className={live ? "quote-state live" : "quote-state"}><i />{live ? "LIVE QUOTE" : selectedQuote ? "LAST TICK · STALE" : "WAITING FOR TICK"}</span>
      </div>
      <div className="index-chart-toolbar"><div className="chart-control-group"><span>TIMEFRAME</span>{intervals.map(value => <button key={value} className={interval === value ? "chart-chip active" : "chart-chip"} onClick={() => { setInterval(value); setRange(value === "1d" ? "1mo" : value === "1h" ? "3mo" : value === "1m" ? "1d" : value === "3m" ? "2d" : "5d"); }}>{value}</button>)}</div>
        <div className="chart-control-group"><span>RANGE</span>{[["1d","1D"],["2d","2D"],["5d","5D"],["1mo","1M"],["3mo","3M"]].map(([value,label]) => <button key={value} className={range === value ? "chart-chip active" : "chart-chip"} onClick={() => setRange(value)}>{label}</button>)}</div>
        <div className="chart-control-group chart-mode-group"><span>VIEW</span><button className={mode === "candles" ? "chart-chip active" : "chart-chip"} onClick={() => setMode("candles")}>Candlestick</button><button className={mode === "line" ? "chart-chip active" : "chart-chip"} onClick={() => setMode("line")}>Line</button></div><div className="chart-control-group chart-zoom-group"><span>ZOOM</span><button className="chart-chip" onClick={() => setZoom(value => Math.max(.5, Number((value - .25).toFixed(2))))} disabled={zoom <= .5}>−</button><button className="chart-chip" onClick={() => setZoom(1)}>Reset</button><button className="chart-chip" onClick={() => setZoom(value => Math.min(3, Number((value + .25).toFixed(2))))} disabled={zoom >= 3}>+</button></div>
      </div>
      <div className="chart-legend"><span><i className="legend-up" /> Bullish</span><span><i className="legend-down" /> Bearish</span><span>Bars: {candles.length.toLocaleString("en-IN")}</span><span>Latest bar: {lastBar}</span><span>{chartUpdated ? `Updated ${chartUpdated.toLocaleTimeString("en-IN")}` : ""}</span></div>
      {chartLoading && <div className="chart-message">Loading {interval} candles…</div>}
      {!chartLoading && candles.length > 0 && <PriceChart candles={candles} mode={mode} zoom={zoom} />}
      {!chartLoading && candles.length === 0 && <div className="chart-empty"><strong>{chartError ? "Chart data unavailable" : "Waiting for chart data"}</strong><p>{chartError || "Choose a timeframe to load stored market candles."}</p></div>}
      <div className="index-chart-footer"><span>OHLCV · {interval} · Source: Dhan historical API</span><span>Hover a candle to inspect Open / High / Low / Close / Volume.</span></div>
    </div>
    <div className="terminal-panel index-candle-table"><div className="panel-heading"><div><span className="eyebrow">RECENT BAR DATA</span><h3>Latest candles</h3></div><span className="muted tiny">Showing last 12 closed bars</span></div><div className="table-scroll"><table className="data-table"><thead><tr><th>Time</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th></tr></thead><tbody>{candles.slice(-12).reverse().map(c => <tr key={c.timestamp}><td>{new Date(c.timestamp).toLocaleString("en-IN")}</td><td>{fmt(c.open)}</td><td>{fmt(c.high)}</td><td>{fmt(c.low)}</td><td className={Number(c.close) >= Number(c.open) ? "up" : "down"}>{fmt(c.close)}</td><td>{fmt(c.volume, 0)}</td></tr>)}{!candles.length && <tr><td colSpan={6} className="empty-cell">No candles returned for this selection.</td></tr>}</tbody></table></div></div>
    <p className="footnote">Live index quotes are supplied by the Dhan feed. The chart uses persisted, completed candles; the newest in-progress candle is not fabricated. Historical chart availability depends on collected or imported candle data. This screen is market-data only and does not place orders.</p>
  </section>;
}
