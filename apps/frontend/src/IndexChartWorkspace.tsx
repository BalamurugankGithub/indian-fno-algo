import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  createChart, CandlestickSeries, LineSeries, ColorType, CrosshairMode,
} from "lightweight-charts";
import { calculateNiftyHeadline, isNseMarketSessionOpen, loadLastCompletedNiftySession, type AppTheme, type DailySessionValue } from "./marketHeadline";

type Quote = { timestamp: string; received_at?: string | null; last_price: string; open?: string | null; high?: string | null; low?: string | null; close?: string | null; cumulative_volume?: number | null };
type IndexQuote = { instrument_id: string; symbol: string; display_name: string; exchange: string; quote: Quote | null };
type QuoteResponse = { provider_id: string; feed_status: string; accepted_ticks: number; connection_count: number; last_message_at?: string | null; quotes: IndexQuote[] };
type Candle = { instrument_id: string; interval: string; timestamp: string; open: string; high: string; low: string; close: string; volume: number; source: string };
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[]; source_interval?: string; request_batches?: number; available_history_start?: string; available_history_end?: string; requested_history_start?: string; requested_history_end?: string; documented_retention_start?: string; timezone?: string };
type ChartMode = "candles" | "line";
type RangeKey = "1D" | "1W" | "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "MAX";
const intervals = ["1m", "3m", "5m", "15m", "25m", "30m", "1h"] as const;
const ranges: RangeKey[] = ["1D", "1W", "1M", "3M", "6M", "1Y", "3Y", "5Y", "MAX"];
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
  const displayRef = useRef<{ range: RangeKey; interval: string; mode: ChartMode }>({ range, interval, mode });
  const [candles, setCandles] = useState<Candle[]>([]);
  const [hovered, setHovered] = useState<Candle | null>(null);
  const [quoteError, setQuoteError] = useState("");
  const [chartError, setChartError] = useState("");
  const [chartLoading, setChartLoading] = useState(false);
  const [chartUpdated, setChartUpdated] = useState<Date | null>(null);
  const [coverage, setCoverage] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const chartHost = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<any>(null);
  const seriesRef = useRef<any>(null);
  const lastPriceLineRef = useRef<any>(null);
  const chartRequestRef = useRef(0);
  const shouldFitContentRef = useRef(true);
  const candleByTime = useMemo(() => new Map(candles.map(c => [Math.floor(new Date(c.timestamp).getTime() / 1000), c])), [candles]);

  const selected = quotes?.quotes.find(q => q.instrument_id === selectedId) ?? quotes?.quotes.find(q => q.symbol.toUpperCase() === "NIFTY") ?? null;
  const instrumentId = selected?.instrument_id ?? selectedId;
  const selectedQuote = selected?.quote ?? null;
  const quoteAge = ageMs(selectedQuote);
  const live = quotes?.feed_status === "CONNECTED" && quoteAge !== null && quoteAge <= 5000;
  const latest = candles[candles.length - 1] ?? null;
  const activeBar = hovered ?? latest;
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

  useEffect(() => { displayRef.current = { range, interval: requestInterval, mode }; }, [range, interval, requestInterval, mode]);

  const loadCandles = useCallback(async () => {
    if (!instrumentId) return;
    const requestId = ++chartRequestRef.current;
    setChartLoading(true); setChartError(""); setHovered(null); setCoverage(""); shouldFitContentRef.current = true; setCandles([]);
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

  useEffect(() => {
    if (!chartHost.current) return;
    const palette = theme === "light"
      ? { background: "#ffffff", text: "#344054", grid: "#edf0f4", border: "#d9e0e8", crosshair: "#667085", label: "#344054" }
      : theme === "midnight"
        ? { background: "#11152b", text: "#b5bfd8", grid: "#252b49", border: "#343b5d", crosshair: "#a5b4fc", label: "#252b49" }
        : { background: "#0b1421", text: "#9aabc2", grid: "#1d2a3a", border: "#2b3a4d", crosshair: "#8ca0b8", label: "#30445d" };
    const chart = createChart(chartHost.current, {
      width: chartHost.current.clientWidth || 900, height: 460,
      layout: { background: { type: ColorType.Solid, color: palette.background }, textColor: palette.text, fontFamily: "Inter, system-ui, sans-serif" },
      grid: { vertLines: { color: palette.grid }, horzLines: { color: palette.grid } },
      rightPriceScale: { borderColor: palette.border, autoScale: true, scaleMargins: { top: 0.12, bottom: 0.12 } },
      timeScale: { borderColor: palette.border, timeVisible: true, secondsVisible: false, rightOffset: 8, barSpacing: 9, minBarSpacing: 0.1, tickMarkFormatter: (time: any) => { const v = displayRef.current; const date = new Date(Number(time) * 1000); if (v.range === "1D") return date.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" }); if (v.range === "1W") return date.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit" }); if (["1M", "3M"].includes(v.range)) return date.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short" }); if (["6M", "1Y"].includes(v.range)) return date.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "2-digit" }); return date.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", month: "short", year: "2-digit" }); } },
      localization: { locale: "en-IN", timeFormatter: (time: any) => new Date(Number(time) * 1000).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium" }) },
      crosshair: { mode: CrosshairMode.Normal, vertLine: { color: palette.crosshair, width: 1, style: 2, labelBackgroundColor: palette.label }, horzLine: { color: palette.crosshair, width: 1, style: 2, labelVisible: true, labelBackgroundColor: palette.label } },
      // Keep axis gestures independent: dragging the right axis adjusts price,
      // while dragging the bottom axis adjusts time. Wheel handling is routed
      // explicitly below instead of letting the chart-wide wheel handler alter
      // the time scale while the pointer is over the price axis.
      // Wheel over the plot zooms the time axis. Axis-specific wheel
      // gestures are intercepted by routeAxisWheel above and remain isolated.
      handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: { time: true, price: true }, mouseWheel: true, pinch: true },
    });
    chartRef.current = chart;
    const routeAxisWheel = (event: WheelEvent) => {
      const host = chartHost.current;
      if (!host) return;
      const rect = host.getBoundingClientRect();
      const overRightPriceAxis = event.clientX >= rect.right - 90 && event.clientY < rect.bottom - 38;
      const overBottomTimeAxis = event.clientY >= rect.bottom - 38 && event.clientX < rect.right - 90;
      const factor = Math.exp(Math.max(-2, Math.min(2, event.deltaY * 0.0015)));
      if (overRightPriceAxis) {
        const priceScale = chart.priceScale("right");
        const visible = priceScale.getVisibleRange();
        if (!visible) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        const center = (visible.from + visible.to) / 2;
        const halfSpan = Math.max(0.000001, (visible.to - visible.from) * factor / 2);
        priceScale.setVisibleRange({ from: center - halfSpan, to: center + halfSpan });
      } else if (overBottomTimeAxis) {
        const timeScale = chart.timeScale();
        const visible = timeScale.getVisibleLogicalRange();
        if (!visible) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        const center = (visible.from + visible.to) / 2;
        const halfSpan = Math.max(0.5, (visible.to - visible.from) * factor / 2);
        timeScale.setVisibleLogicalRange({ from: center - halfSpan, to: center + halfSpan });
      }
    };
    chartHost.current.addEventListener("wheel", routeAxisWheel, { capture: true, passive: false });
    const resizeChart = () => {
      const host = chartHost.current;
      const activeChart = chartRef.current;
      if (!host || !activeChart) return;
      const width = Math.floor(host.clientWidth);
      const height = Math.floor(host.clientHeight);
      if (width > 0 && height > 0) activeChart.resize(width, height);
    };
    const observer = new ResizeObserver(resizeChart);
    observer.observe(chartHost.current);
    const onFullscreenChange = () => window.requestAnimationFrame(resizeChart);
    document.addEventListener("fullscreenchange", onFullscreenChange);
    window.addEventListener("resize", resizeChart);
    window.requestAnimationFrame(resizeChart);
    return () => {
      observer.disconnect();
      chartHost.current?.removeEventListener("wheel", routeAxisWheel, true);
      document.removeEventListener("fullscreenchange", onFullscreenChange);
      window.removeEventListener("resize", resizeChart);
      chart.remove(); chartRef.current = null; seriesRef.current = null;
    };
  }, [theme]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.timeScale().applyOptions({ timeVisible: requestInterval !== "1d" && (range === "1D" || range === "1W") });
  }, [range, requestInterval, theme]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    if (seriesRef.current) { chart.removeSeries(seriesRef.current); seriesRef.current = null; }
    const common = { priceLineVisible: true, lastValueVisible: true, priceFormat: { type: "price", precision: 2, minMove: 0.05 } };
    if (mode === "candles") {
      seriesRef.current = chart.addSeries(CandlestickSeries, { ...common, upColor: "#26a69a", downColor: "#ef5350", borderUpColor: "#26a69a", borderDownColor: "#ef5350", wickUpColor: "#26a69a", wickDownColor: "#ef5350" });
    } else if (mode === "line") {
      seriesRef.current = chart.addSeries(LineSeries, { ...common, color: "#3b9eff", lineWidth: 2, crosshairMarkerVisible: true });
    }
    const current = seriesRef.current;
    const chartData = candles.map(c => {
      const time = Math.floor(new Date(c.timestamp).getTime() / 1000);
      if (mode === "line") return { time, value: Number(c.close) };
      return { time, open: Number(c.open), high: Number(c.high), low: Number(c.low), close: Number(c.close) };
    });
    // Always render the complete candle array supplied to this series. Do not
    // reuse a previous range's time viewport after a range/timeframe selection.
    current.setData(chartData);
    if (lastPriceLineRef.current) {
      try { current.removePriceLine(lastPriceLineRef.current); } catch { /* previous series was removed */ }
      lastPriceLineRef.current = null;
    }
    // An empty interim series must not consume the fit request. Once the
    // selected range's candles arrive, fitContent displays the entire returned
    // dataset instead of retaining a stale viewport from the previous range.
    if (candles.length === 0) {
      shouldFitContentRef.current = true;
    } else if (shouldFitContentRef.current) {
      chart.timeScale().fitContent();
      shouldFitContentRef.current = false;
    }
    const crosshair = (param: any) => {
      if (!param?.time || !param.seriesData) { setHovered(null); return; }
      const stamp = typeof param.time === "number" ? param.time : null;
      setHovered(stamp ? candleByTime.get(stamp) ?? null : null);
    };
    chart.subscribeCrosshairMove(crosshair);
    return () => chart.unsubscribeCrosshairMove(crosshair);
  }, [candles, mode, theme, latest, candleByTime]);

  // Selected date ranges are hard boundaries. No automatic older-history
  // append is performed when fitContent runs (which previously expanded 3Y to 5Y).



  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    if (lastPriceLineRef.current) {
      try { series.removePriceLine(lastPriceLineRef.current); } catch { /* chart series was replaced */ }
      lastPriceLineRef.current = null;
    }
    const price = selectedQuote?.last_price ?? latest?.close;
    if (price !== undefined && price !== null && Number.isFinite(Number(price))) {
      lastPriceLineRef.current = series.createPriceLine({ price: Number(price), color: "#e3b341", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: selectedQuote ? "LTP" : "Last" });
    }
  }, [selectedQuote?.last_price, latest?.close, mode, theme]);

  const onRefresh = async () => { setRefreshing(true); await Promise.all([refreshQuotes(), loadCandles()]); setRefreshing(false); };
  const setLatest = () => chartRef.current?.timeScale().scrollToRealTime();
  // Zoom the plotted time window around its centre without changing the
  // independent right-side price scale.
  const zoomTimeScale = (factor: number) => {
    const timeScale = chartRef.current?.timeScale();
    const visible = timeScale?.getVisibleLogicalRange();
    if (!visible) return;
    const center = (visible.from + visible.to) / 2;
    const currentSpan = Math.max(2, visible.to - visible.from);
    const nextSpan = Math.max(2, Math.min(candles.length || currentSpan, currentSpan * factor));
    timeScale.setVisibleLogicalRange({ from: center - nextSpan / 2, to: center + nextSpan / 2 });
  };
  const switchChartMode = () => {
    if (mode === "line") {
      const node = chartHost.current?.closest(".index-chart-panel");
      if (node && !document.fullscreenElement) {
        try {
          const request = node.requestFullscreen({ navigationUI: "hide" });
          setMode("candles");
          void request.then(() => window.requestAnimationFrame(() => {
            const host = chartHost.current;
            if (host && chartRef.current) chartRef.current.resize(host.clientWidth, host.clientHeight);
          })).catch(error => setChartError(error instanceof Error ? "Full screen unavailable: " + error.message : "Full screen is unavailable in this browser window."));
          return;
        } catch (error) {
          setChartError(error instanceof Error ? "Full screen unavailable: " + error.message : "Full screen is unavailable in this browser window.");
        }
      }
      setMode("candles");
      return;
    }
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    setMode("line");
  };
  const resetView = () => chartRef.current?.timeScale().fitContent();
  const toggleFullscreen = async () => {
    const node = chartHost.current?.closest(".index-chart-panel");
    if (!node) return;
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await node.requestFullscreen({ navigationUI: "hide" });
      window.requestAnimationFrame(() => {
        const host = chartHost.current;
        if (host && chartRef.current) chartRef.current.resize(host.clientWidth, host.clientHeight);
      });
    } catch (error) {
      setChartError(error instanceof Error ? "Full screen unavailable: " + error.message : "Full screen is unavailable in this browser window.");
    }
  };

  return <section className="index-terminal-workspace">
    {onBack && <button type="button" className="chart-back-button" onClick={onBack}>← Back to Market Watch</button>}
    <div className="index-workspace-heading">
      <div><span className="eyebrow">NSE · NIFTY 50 CHART</span><h2>{mode === "line" ? "NIFTY 50 · Price Graph" : "NIFTY 50 · Trading Terminal"}</h2><p className="muted small">{mode === "line" ? "Historical NIFTY price trend. Hover the line to inspect the exact index value." : "Candlestick terminal. Hover a candle to inspect its exact price and OHLCV."}</p></div>
      <div className="index-feed-meta"><span className={quotes?.feed_status === "CONNECTED" ? "feed-state connected" : "feed-state"}><i />{quotes?.feed_status?.replace(/_/g, " ") ?? "CHECKING FEED"}</span><button className="refresh-button" onClick={() => void onRefresh()} disabled={refreshing}>{refreshing ? "Refreshing…" : "Refresh"}</button></div>
    </div>
    {quoteError && <div className="notice" role="alert">{quoteError}</div>}
    <div className="terminal-panel index-chart-panel">
      <div className="index-chart-heading">
        <div><span className="eyebrow">PRICE CHART · {selected?.exchange ?? "NSE"}</span><h2>{selected?.display_name ?? "NIFTY 50"} <span className="chart-instrument">{instrumentId}</span></h2>
          <div className="index-chart-price-row"><strong>{headlinePrice !== null && headlinePrice !== undefined ? `₹${fmt(headlinePrice)}` : "—"}</strong>
            <span className={headlineChange !== null && headlineChange >= 0 ? "up" : "down"}>{headlineChange === null ? "Change unavailable" : `${headlineChange >= 0 ? "+" : ""}${fmt(headlineChange)} (${headlineChangePct! >= 0 ? "+" : ""}${fmt(headlineChangePct!)}%)`}</span></div>
        </div><span className={live ? "quote-state live" : "quote-state"}><i />{live ? "LIVE QUOTE" : selectedQuote ? "LAST TICK · STALE" : "WAITING FOR TICK"}</span>
      </div>
      <div className="index-chart-toolbar">
        <div className="chart-control-group"><button className={mode === "candles" ? "chart-chip active" : "chart-chip"} onClick={switchChartMode}>{mode === "line" ? "Switch to Terminal" : "Switch to Line Graph"}</button></div>
        {mode === "candles" && <><div className="chart-control-group"><span>TIMEFRAME</span>{intervals.map(value => <button key={value} className={interval === value ? "chart-chip active" : "chart-chip"} onClick={() => setInterval(value)}>{value.toUpperCase()}</button>)}</div><div className="chart-control-group terminal-range-controls"><span>DATE RANGE</span>{ranges.map(value => <button key={value} className={range === value ? "chart-chip active" : "chart-chip"} onClick={() => setRange(value)}>{value}</button>)}</div></>}
        <div className="chart-control-group"><span>ZOOM</span><button className="chart-chip" onClick={() => zoomTimeScale(0.7)} aria-label="Zoom in">＋ Zoom in</button><button className="chart-chip" onClick={() => zoomTimeScale(1.4)} aria-label="Zoom out">－ Zoom out</button><button className="chart-chip" onClick={resetView}>Fit / Reset</button></div>
        {mode === "candles" && (<div className="chart-control-group"><span>DISPLAY</span><span className="chart-theme-label">APP THEME · {theme.toUpperCase()}</span><button className="chart-chip" onClick={() => chartRef.current?.priceScale("right").applyOptions({ autoScale: true })}>Auto scale</button><button className="chart-chip" onClick={setLatest}>Latest</button><button className="chart-chip" onClick={() => void toggleFullscreen()}>Exit full screen</button></div>)}
      </div>
      <div className="chart-hover-readout">
        <strong>{selected?.display_name ?? "NIFTY 50"} · NSE</strong><span>{activeBar ? new Date(activeBar.timestamp).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium" }) + " IST" : "Move crosshair over the graph"}</span>
        {mode === "line" ? <span className="hover-exact-value">NIFTY VALUE <b>₹{fmt(activeBar?.close)}</b></span> : <><span>O <b>{fmt(activeBar?.open)}</b></span><span>H <b>{fmt(activeBar?.high)}</b></span><span>L <b>{fmt(activeBar?.low)}</b></span><span>C <b>{fmt(activeBar?.close)}</b></span><span>Vol <b>{fmt(activeBar?.volume, 0)}</b></span></>}
      </div>
      {chartLoading && <div className="chart-message">Loading genuine {requestInterval.toUpperCase()} data from DhanHQ…</div>}
      {chartError && !chartLoading && <div className="chart-error" role="alert">{chartError}</div>}
      <div className={`index-chart-canvas ${theme}`} ref={chartHost} />
      <div className={`index-chart-toolbar range-toolbar ${mode === "candles" ? "terminal-range-toolbar-placeholder" : ""}`}>
        {mode === "line" && <div className="chart-control-group"><span>DATE RANGE</span>{ranges.map(value => <button key={value} className={range === value ? "chart-chip active" : "chart-chip"} onClick={() => setRange(value)}>{value}</button>)}</div>}
      </div>
      <div className="chart-navigation-footer"><span>{candles.length.toLocaleString("en-IN")} bars · {requestInterval.toUpperCase()} data · Dhan historical API · IST</span><span>{coverage ? "Coverage: " + coverage : ""}</span><span>{chartUpdated ? `Updated ${chartUpdated.toLocaleTimeString("en-IN")}` : "Not loaded"}</span></div>
    </div>
    {mode === "candles" && <div className="terminal-panel index-candle-table"><div className="panel-heading"><div><span className="eyebrow">RECENT BAR DATA</span><h3>Latest candles</h3></div><span className="muted tiny">Latest 12 returned candles</span></div><div className="table-scroll"><table className="data-table"><thead><tr><th>Time (IST)</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th></tr></thead><tbody>{candles.slice(-12).reverse().map(c => <tr key={c.timestamp}><td>{new Date(c.timestamp).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}</td><td>{fmt(c.open)}</td><td>{fmt(c.high)}</td><td>{fmt(c.low)}</td><td className={Number(c.close) >= Number(c.open) ? "up" : "down"}>{fmt(c.close)}</td><td>{fmt(c.volume, 0)}</td></tr>)}{!candles.length && <tr><td colSpan={6} className="empty-cell">No candles returned for this selection.</td></tr>}</tbody></table></div></div>}
    <p className="footnote">Historical candles are fetched from DhanHQ using the operator-verified index mapping. The chart never generates placeholder prices. Intraday retention is subject to Dhan's current API availability and account permissions. Charting powered by <a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a>. Live order execution is not part of this screen.</p>
  </section>;
}
