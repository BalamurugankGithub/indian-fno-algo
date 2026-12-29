import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ChartEngine, { type ChartEngineHandle } from "./ChartEngine";
import ChartToolbar from "./ChartToolbar";
import ChartHoverReadout from "./ChartHoverReadout";
import { normalizeChartBars } from "./chartData";
import type { ChartBar, ChartMode, ChartRange } from "./chartTypes";
import { NIFTY_CHART_CONFIG } from "./chartConfigurations";
import { calculateNiftyHeadline, isNseMarketSessionOpen, loadLastCompletedNiftySession, type AppTheme, type DailySessionValue } from "./marketHeadline";

type Quote = { timestamp: string; received_at?: string | null; last_price: string; open?: string | null; high?: string | null; low?: string | null; close?: string | null; cumulative_volume?: number | null };
type IndexQuote = { instrument_id: string; symbol: string; display_name: string; exchange: string; quote: Quote | null };
type QuoteResponse = { provider_id: string; feed_status: string; market_data_status?: string; subscription_mode?: string; accepted_ticks: number; connection_count: number; last_message_at?: string | null; last_accepted_tick_at?: string | null; quotes: IndexQuote[] };
type Candle = { instrument_id: string; interval: string; timestamp: string; open: string; high: string; low: string; close: string; volume: number | null; source: string; volume_available?: boolean };
type LiveCandleResponse = { instrument_id: string; interval: string; candles: Candle[]; forming: boolean; volume_available: boolean; worker_status: string };
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[]; source_interval?: string; request_batches?: number; available_history_start?: string; available_history_end?: string; requested_history_start?: string; requested_history_end?: string; documented_retention_start?: string; timezone?: string };
type RangeKey = ChartRange;
const intervals = NIFTY_CHART_CONFIG.supportedIntervals;
const ranges: RangeKey[] = NIFTY_CHART_CONFIG.supportedRanges;
const fmt = (value: string | number | null | undefined, digits = 2) => value === null || value === undefined || value === "" || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const istDate = (date: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
const ageMs = (q: Quote | null) => q ? Math.max(0, Date.now() - new Date(q.received_at || q.timestamp).getTime()) : null;

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  const body = await response.text();
  if (!response.ok) {
    let detail = body || `HTTP ${response.status}`;
    try {
      const parsed = JSON.parse(body);
      detail = typeof parsed.detail === "string" ? parsed.detail : (parsed.detail?.message ? parsed.detail.message + (parsed.detail.provider_code ? " Provider code: " + parsed.detail.provider_code + "." : "") + (parsed.detail.provider_message ? " Dhan: " + parsed.detail.provider_message : "") + (parsed.detail.requested_from ? " Requested: " + parsed.detail.requested_from + " to " + parsed.detail.requested_to + "." : "") + (parsed.detail.available_from ? " Available from " + parsed.detail.available_from + " to " + parsed.detail.available_to + "." : "") : JSON.stringify(parsed.detail ?? parsed));
    } catch { /* retain response text */ }
    throw new Error(detail);
  }
  return JSON.parse(body) as T;
}

function rangeStart(range: RangeKey, interval: string, today: Date): string {
  if (range === "MAX") {
    // Daily MAX is intentionally bounded to 2021 onward. Intraday MAX stays
    // within Dhan's rolling five-year retention window.
    if (interval === "1d") return "2021-01-01";
    const d = new Date(today);
    d.setFullYear(d.getFullYear() - 5);
    return istDate(d);
  }
  const todayIst = istDate(today);
  const [year, month, day] = todayIst.split("-").map(Number);
  // Perform calendar arithmetic in UTC using the IST calendar date. This avoids
  // browser-machine timezone/DST differences shifting a requested range by a day.
  const d = new Date(Date.UTC(year, month - 1, day));
  if (range === "1W" || range === "1D") d.setUTCDate(d.getUTCDate() - 7);
  else {
    const months: Record<string, number> = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "3Y": 36, "5Y": 60 };
    const amount = months[range] ?? 1;
    const originalDay = d.getUTCDate();
    d.setUTCDate(1);
    d.setUTCMonth(d.getUTCMonth() - amount);
    const lastDay = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate();
    d.setUTCDate(Math.min(originalDay, lastDay));
  }
  return d.toISOString().slice(0, 10);
}
function toIsoIst(date: string, end = false) {
  return new Date(`${date}T${end ? "23:59:59" : "00:00:00"}+05:30`).toISOString();
}

export default function IndexChartWorkspace({ selectedInstrumentId = "NSE:NIFTY:INDEX", onBack, theme }: { selectedInstrumentId?: string; onBack?: () => void; theme: AppTheme }) {
  const [quotes, setQuotes] = useState<QuoteResponse | null>(null);
  const [selectedId, setSelectedId] = useState(selectedInstrumentId);
  const [interval, setInterval] = useState<(typeof intervals)[number]>("5m");
  const [mode, setMode] = useState<ChartMode>("line");
  const [lineRange, setLineRange] = useState<RangeKey>("1D");
  const [terminalRange, setTerminalRange] = useState<RangeKey>("1D");
  const range = mode === "line" ? lineRange : terminalRange;
  const setRange = (value: RangeKey) => mode === "line" ? setLineRange(value) : setTerminalRange(value);
  const [candles, setCandles] = useState<Candle[]>([]);
  const [hovered, setHovered] = useState<ChartBar | null>(null);
  const [quoteError, setQuoteError] = useState("");
  const [chartError, setChartError] = useState("");
  const [chartLoading, setChartLoading] = useState(false);
  const [chartUpdated, setChartUpdated] = useState<Date | null>(null);
  const [coverage, setCoverage] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const chartEngineRef = useRef<ChartEngineHandle | null>(null);
  const chartRequestRef = useRef(0);
  const liveCandleTimestampsRef = useRef<Set<string>>(new Set());
  const liveCandleSignatureRef = useRef("");
  const liveCandleRequestRef = useRef(0);
  const chartBars = useMemo(() => normalizeChartBars(candles), [candles]);

  const selected = quotes?.quotes.find(q => q.instrument_id === selectedId) ?? quotes?.quotes.find(q => q.symbol.toUpperCase() === "NIFTY") ?? null;
  const instrumentId = selected?.instrument_id ?? selectedId;
  const selectedQuote = selected?.quote ?? null;
  const quoteAge = ageMs(selectedQuote);
  const live = (quotes?.market_data_status === "RECEIVING" || (!quotes?.market_data_status && quotes?.feed_status === "CONNECTED")) && quoteAge !== null && quoteAge <= 5000;
  const feedLabel = quotes?.market_data_status ?? (live ? "RECEIVING" : quotes?.feed_status ?? "DISCONNECTED");
  const latest = candles[candles.length - 1] ?? null;
  const activeBar = hovered ?? chartBars[chartBars.length - 1] ?? null;
  const sessionOpen = isNseMarketSessionOpen();
  const [dailySession, setDailySession] = useState<DailySessionValue | null>(null);
  const headline = calculateNiftyHeadline(selectedQuote, live, dailySession);
  const headlinePrice = headline.price;
  const headlineChange = headline.change;
  const headlineChangePct = headline.percent;

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const result = await loadLastCompletedNiftySession(instrumentId, sessionOpen);
        if (active) setDailySession(result);
      } catch {
        if (active) setDailySession(null);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 60000);
    return () => { active = false; window.clearInterval(timer); };
  }, [instrumentId, sessionOpen]);

  useEffect(() => { setSelectedId(selectedInstrumentId); }, [selectedInstrumentId]);

  const refreshQuotes = useCallback(async () => {
    try { setQuotes(await getJson<QuoteResponse>("/api/v1/market-data/quotes")); setQuoteError(""); }
    catch (e) { setQuoteError(e instanceof Error ? e.message : "Unable to load index quotes"); }
  }, []);

  const requestInterval = mode === "line" ? (range === "1D" || range === "1W" ? "5m" : "1d") : interval;

  const loadCandles = useCallback(async () => {
    if (!instrumentId) return;
    const requestId = ++chartRequestRef.current;
    setChartLoading(true); setChartError(""); setHovered(null); setCoverage(""); setCandles([]); liveCandleTimestampsRef.current = new Set(); liveCandleSignatureRef.current = "";
    try {
      const today = new Date();
      let from = rangeStart(range, requestInterval, today);
      const to = istDate(today);
      if (range === "1D") from = rangeStart("1D", requestInterval, today);
      const params = new URLSearchParams({
        instrument_id: instrumentId, interval: requestInterval,
        start: toIsoIst(from), end: toIsoIst(to, true),
      });
      const result = await getJson<CandleResponse>(`/api/v1/market-data/history?${params.toString()}`);
      if (requestId !== chartRequestRef.current) return;
      // Normalize order at the UI boundary: the 1D view must use the most
      // recent trading session returned by Dhan, not assume provider array order.
      const requestedFrom = new Date(toIsoIst(from)).getTime();
      const requestedTo = new Date(toIsoIst(to, true)).getTime();
      // Enforce the requested range at the display boundary; provider batch
      // edges must never leak neighbouring dates into the selected chart.
      let next = [...result.candles].filter(c => {
        const stamp = new Date(c.timestamp).getTime();
        return Number.isFinite(stamp) && stamp >= requestedFrom && stamp <= requestedTo;
      }).sort((a, b) => a.timestamp.localeCompare(b.timestamp));
      if (range === "1D" && next.length) {
        const latestTimestamp = next.reduce((latest, candle) =>
          candle.timestamp > latest ? candle.timestamp : latest, next[0].timestamp);
        const lastDate = istDate(new Date(latestTimestamp));
        next = next.filter(c => istDate(new Date(c.timestamp)) === lastDate);
      }
      setCandles(next);
      const displayedStart = next.length ? new Date(next[0].timestamp).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
      const displayedEnd = next.length ? new Date(next[next.length - 1].timestamp).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
      const providerStart = result.available_history_start ? new Date(result.available_history_start).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
      const providerEnd = result.available_history_end ? new Date(result.available_history_end).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
      const requestedStart = result.requested_history_start ? new Date(result.requested_history_start).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : from;
      const requestedEnd = result.requested_history_end ? new Date(result.requested_history_end).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : to;
      setCoverage(next.length
        ? "Displayed " + displayedStart + " – " + displayedEnd + (providerStart && providerEnd && (providerStart !== displayedStart || providerEnd !== displayedEnd) ? " · API returned " + providerStart + " – " + providerEnd : "") + " · requested " + requestedStart + " – " + requestedEnd + " · " + (result.request_batches ?? 1) + " batches"
        : "Requested " + requestedStart + " – " + requestedEnd + " · no candles returned");
      setChartUpdated(new Date());
      if (!next.length) setChartError("Dhan returned no historical candles for this selection. The API may not retain this interval/date range for your account. No substitute timeframe or sample prices are displayed.");
    } catch (e) {
      if (requestId !== chartRequestRef.current) return;
      setCandles([]); setCoverage("");
      setChartError(e instanceof Error ? e.message : "Unable to load Dhan historical candles");
    } finally {
      if (requestId === chartRequestRef.current) setChartLoading(false);
    }
  }, [instrumentId, requestInterval, range]);

  useEffect(() => {
    void refreshQuotes();
    const timer = window.setInterval(() => void refreshQuotes(), 2000);
    return () => window.clearInterval(timer);
  }, [refreshQuotes]);
  useEffect(() => { void loadCandles(); }, [loadCandles]);

  const refreshLiveCandles = useCallback(async () => {
    if (!instrumentId) return;
    const requestId = ++liveCandleRequestRef.current;
    const today = new Date();
    const from = rangeStart(range, requestInterval, today);
    const to = istDate(today);
    const params = new URLSearchParams({
      instrument_id: instrumentId, interval: requestInterval,
      start: toIsoIst(from), end: toIsoIst(to, true),
    });
    try {
      const result = await getJson<LiveCandleResponse>(`/api/v1/market-data/live-candles?${params.toString()}`);
      if (requestId !== liveCandleRequestRef.current) return;
      const liveCandles = result.candles.map(candle => ({
        ...candle,
        volume: result.volume_available ? candle.volume : null,
        volume_available: result.volume_available,
      }));
      const signature = JSON.stringify(liveCandles);
      if (signature === liveCandleSignatureRef.current) return;
      liveCandleSignatureRef.current = signature;
      const liveTimestamps = new Set(liveCandles.map(candle => candle.timestamp));
      setCandles(current => {
        const historical = current.filter(candle => !liveCandleTimestampsRef.current.has(candle.timestamp));
        const merged = new Map(historical.map(candle => [candle.timestamp, candle]));
        for (const candle of liveCandles) merged.set(candle.timestamp, candle);
        liveCandleTimestampsRef.current = liveTimestamps;
        return [...merged.values()].sort((a, b) => a.timestamp.localeCompare(b.timestamp));
      });
    } catch {
      // Keep the last confirmed chart data if the optional live-candle endpoint is unavailable.
    }
  }, [instrumentId, range, requestInterval]);

  useEffect(() => {
    void refreshLiveCandles();
    const timer = window.setInterval(() => void refreshLiveCandles(), 2000);
    return () => { window.clearInterval(timer); liveCandleRequestRef.current += 1; };
  }, [refreshLiveCandles]);

  const onRefresh = async () => { setRefreshing(true); await Promise.all([refreshQuotes(), loadCandles(), refreshLiveCandles()]); setRefreshing(false); };
  const setLatest = () => chartEngineRef.current?.scrollToLatest();
  const zoomTimeScale = (factor: number) => chartEngineRef.current?.zoomTimeScale(factor);
  const switchChartMode = () => {
    if (mode === "line") {
      setMode("candles");
      void chartEngineRef.current?.enterFullscreen().catch(error => setChartError(error instanceof Error ? "Full screen unavailable: " + error.message : "Full screen is unavailable in this browser window."));
      return;
    }
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    setMode("line");
  };
  const resetView = () => chartEngineRef.current?.fitContent();
  const exitTerminalToLineGraph = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
    } catch (error) {
      setChartError(error instanceof Error ? "Unable to exit full screen: " + error.message : "Unable to exit full screen.");
    }
    setHovered(null);
    setMode("line");
  };
  const toggleFullscreen = async () => {
    try { await chartEngineRef.current?.toggleFullscreen(); }
    catch (error) {
      setChartError(error instanceof Error ? "Full screen unavailable: " + error.message : "Full screen is unavailable in this browser window.");
    }
  };

  return <section className="index-terminal-workspace">
    {onBack && <button type="button" className="chart-back-button" onClick={onBack}>← Back to Market Watch</button>}
    <div className="index-workspace-heading">
      <div><span className="eyebrow">NSE · NIFTY 50 CHART</span><h2>{mode === "line" ? "NIFTY 50 · Price Graph" : "NIFTY 50 · Trading Terminal"}</h2><p className="muted small">{mode === "line" ? "Historical NIFTY price trend. Hover the line to inspect the exact index value." : "Candlestick terminal. Hover a candle to inspect its exact price and OHLCV."}</p></div>
      <div className="index-feed-meta"><span className={live ? "feed-state connected" : "feed-state"}><i />{feedLabel.replace(/_/g, " ")}</span><button className="refresh-button" onClick={() => void onRefresh()} disabled={refreshing}>{refreshing ? "Refreshing…" : "Refresh"}</button></div>
    </div>
    {quoteError && <div className="notice" role="alert">{quoteError}</div>}
    <div className="terminal-panel index-chart-panel">
      <div className="index-chart-heading">
        <div><span className="eyebrow">PRICE CHART · {selected?.exchange ?? "NSE"}</span><h2>{selected?.display_name ?? "NIFTY 50"} <span className="chart-instrument">{instrumentId}</span></h2>
          <div className="index-chart-price-row"><strong>{headlinePrice !== null && headlinePrice !== undefined ? `₹${fmt(headlinePrice)}` : "—"}</strong>
            <span className={headlineChange !== null && headlineChange >= 0 ? "up" : "down"}>{headlineChange === null ? "Change unavailable" : `${headlineChange >= 0 ? "+" : ""}${fmt(headlineChange)} (${headlineChangePct! >= 0 ? "+" : ""}${fmt(headlineChangePct!)}%)`}</span></div>
        </div><span className={live ? "quote-state live" : "quote-state"}><i />{live ? "LIVE QUOTE" : feedLabel.replace(/_/g, " ")}</span>
      </div>
      <ChartToolbar config={NIFTY_CHART_CONFIG} mode={mode} interval={interval} range={range} theme={theme} placement="top" onModeChange={switchChartMode} onIntervalChange={value => setInterval(value as (typeof intervals)[number])} onRangeChange={setRange} onZoom={zoomTimeScale} onFit={resetView} onAutoScale={() => chartEngineRef.current?.autoScale()} onLatest={setLatest} onFullscreen={() => void exitTerminalToLineGraph()} />
      <ChartHoverReadout instrumentLabel={selected?.display_name ?? NIFTY_CHART_CONFIG.displayName} exchange={selected?.exchange ?? NIFTY_CHART_CONFIG.exchange} mode={mode} bar={activeBar} currencySymbol="₹" timezone={NIFTY_CHART_CONFIG.timezone} />
      {chartLoading && <div className="chart-message">Loading genuine {requestInterval.toUpperCase()} data from DhanHQ…</div>}
      {chartError && !chartLoading && <div className="chart-error" role="alert">{chartError}</div>}
      <ChartEngine ref={chartEngineRef} bars={chartBars} config={NIFTY_CHART_CONFIG} mode={mode} theme={theme} range={range} interval={requestInterval} priceLine={selectedQuote?.last_price != null ? Number(selectedQuote.last_price) : latest?.close != null ? Number(latest.close) : null} priceLineTitle={selectedQuote ? "LTP" : "Last"} onCrosshairMove={setHovered} />
      <ChartToolbar config={NIFTY_CHART_CONFIG} mode={mode} interval={interval} range={range} theme={theme} placement="bottom" onModeChange={switchChartMode} onIntervalChange={value => setInterval(value as (typeof intervals)[number])} onRangeChange={setRange} onZoom={zoomTimeScale} onFit={resetView} onAutoScale={() => chartEngineRef.current?.autoScale()} onLatest={setLatest} onFullscreen={() => void toggleFullscreen()} />
      <div className="chart-navigation-footer"><span>{candles.length.toLocaleString("en-IN")} bars · {requestInterval.toUpperCase()} data · Dhan historical API · IST</span><span>{coverage ? "Coverage: " + coverage : ""}</span><span>Dhan {quotes?.subscription_mode ?? "feed"} · {quotes?.accepted_ticks?.toLocaleString("en-IN") ?? "—"} accepted ticks</span><span>{chartUpdated ? `Updated ${chartUpdated.toLocaleTimeString("en-IN")}` : "Not loaded"}</span></div>
    </div>
    {mode === "candles" && <div className="terminal-panel index-candle-table"><div className="panel-heading"><div><span className="eyebrow">RECENT BAR DATA</span><h3>Latest candles</h3></div><span className="muted tiny">Latest 12 returned candles</span></div><div className="table-scroll"><table className="data-table"><thead><tr><th>Time (IST)</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th></tr></thead><tbody>{candles.slice(-12).reverse().map(c => <tr key={c.timestamp}><td>{new Date(c.timestamp).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}</td><td>{fmt(c.open)}</td><td>{fmt(c.high)}</td><td>{fmt(c.low)}</td><td className={Number(c.close) >= Number(c.open) ? "up" : "down"}>{fmt(c.close)}</td><td>{c.volume_available === false ? "—" : fmt(c.volume, 0)}</td></tr>)}{!candles.length && <tr><td colSpan={6} className="empty-cell">No candles returned for this selection.</td></tr>}</tbody></table></div></div>}
    <p className="footnote">Historical candles are fetched from DhanHQ using the operator-verified index mapping. The chart never generates placeholder prices. Intraday retention is subject to Dhan's current API availability and account permissions. Charting powered by <a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a>. Live order execution is not part of this screen.</p>
  </section>;
}
