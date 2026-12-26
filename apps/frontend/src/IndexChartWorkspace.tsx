import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  createChart, CandlestickSeries, LineSeries, BarSeries, ColorType, CrosshairMode,
} from "lightweight-charts";

type Quote = { timestamp: string; received_at?: string | null; last_price: string; open?: string | null; high?: string | null; low?: string | null; close?: string | null; cumulative_volume?: number | null };
type IndexQuote = { instrument_id: string; symbol: string; display_name: string; exchange: string; quote: Quote | null };
type QuoteResponse = { provider_id: string; feed_status: string; accepted_ticks: number; connection_count: number; last_message_at?: string | null; quotes: IndexQuote[] };
type Candle = { instrument_id: string; interval: string; timestamp: string; open: string; high: string; low: string; close: string; volume: number; source: string };
type CandleResponse = { instrument_id: string; interval: string; count: number; candles: Candle[]; source_interval?: string; request_batches?: number; available_history_start?: string; available_history_end?: string; requested_history_start?: string; requested_history_end?: string; documented_retention_start?: string; timezone?: string };
type ChartMode = "candles" | "line" | "bars";
type RangeKey = "1D" | "1W" | "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "ALL" | "CUSTOM";
const intervals = ["1m", "3m", "5m", "15m", "30m", "1h"] as const;
const ranges: RangeKey[] = ["1D", "1W", "1M", "3M", "6M", "1Y", "3Y", "5Y", "ALL", "CUSTOM"];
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
      detail = typeof parsed.detail === "string" ? parsed.detail : (parsed.detail?.message ? parsed.detail.message + (parsed.detail.available_from ? " Available from " + parsed.detail.available_from + " to " + parsed.detail.available_to + "." : "") : JSON.stringify(parsed.detail ?? parsed));
    } catch { /* retain response text */ }
    throw new Error(detail);
  }
  return JSON.parse(body) as T;
}

function rangeStart(range: RangeKey, interval: string, today: Date): string {
  if (range === "ALL") { if (interval === "1d" || interval === "1w" || interval === "1M") return "1990-07-03"; const d = new Date(today); d.setFullYear(d.getFullYear() - 5); return istDate(d); }
  const d = new Date(today);
  if (range === "1W" || range === "1D") d.setDate(d.getDate() - 7);
  else {
    const months: Record<string, number> = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "3Y": 36, "5Y": 60 };
    const amount = months[range] ?? 1;
    const day = d.getDate();
    d.setDate(1);
    d.setMonth(d.getMonth() - amount);
    const lastDay = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
    d.setDate(Math.min(day, lastDay));
  }
  return istDate(d);
}
function toIsoIst(date: string, end = false) {
  return new Date(`${date}T${end ? "23:59:59" : "00:00:00"}+05:30`).toISOString();
}

export default function IndexChartWorkspace({ selectedInstrumentId = "NSE:NIFTY:INDEX", onInstrumentChange }: { selectedInstrumentId?: string; onInstrumentChange?: (instrumentId: string) => void }) {
  const [quotes, setQuotes] = useState<QuoteResponse | null>(null);
  const [selectedId, setSelectedId] = useState(selectedInstrumentId);
  const [interval, setInterval] = useState<(typeof intervals)[number]>("5m");
  const [mode, setMode] = useState<ChartMode>("candles");
  const [range, setRange] = useState<RangeKey>("1W");
  const [customStart, setCustomStart] = useState(istDate(new Date(Date.now() - 30 * 86400000)));
  const [customEnd, setCustomEnd] = useState(istDate(new Date()));
  const [goToDate, setGoToDate] = useState("");
  const [pendingGoToDate, setPendingGoToDate] = useState<string | null>(null);
  const [candles, setCandles] = useState<Candle[]>([]);
  const [hovered, setHovered] = useState<Candle | null>(null);
  const [quoteError, setQuoteError] = useState("");
  const [chartError, setChartError] = useState("");
  const [chartLoading, setChartLoading] = useState(false);
  const [chartUpdated, setChartUpdated] = useState<Date | null>(null);
  const [coverage, setCoverage] = useState("");
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const chartHost = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<any>(null);
  const seriesRef = useRef<any>(null);
  const lastPriceLineRef = useRef<any>(null);
  const loadingOlderRef = useRef(false);
  const olderExhaustedRef = useRef(false);
  const chartRequestRef = useRef(0);
  const shouldFitContentRef = useRef(true);
  const candleByTime = useMemo(() => new Map(candles.map(c => [Math.floor(new Date(c.timestamp).getTime() / 1000), c])), [candles]);

  const selected = quotes?.quotes.find(q => q.instrument_id === selectedId) ?? quotes?.quotes[0] ?? null;
  const instrumentId = selected?.instrument_id ?? selectedId;
  const selectedQuote = selected?.quote ?? null;
  const quoteAge = ageMs(selectedQuote);
  const live = quotes?.feed_status === "CONNECTED" && quoteAge !== null && quoteAge <= 5000;
  const latest = candles[candles.length - 1] ?? null;
  const activeBar = hovered ?? latest;
  const previousBar = activeBar ? candles.find(c => new Date(c.timestamp).getTime() < new Date(activeBar.timestamp).getTime()) : null;
  const barChange = activeBar && previousBar ? Number(activeBar.close) - Number(previousBar.close) : null;
  const barChangePct = barChange !== null && previousBar && Number(previousBar.close) !== 0 ? barChange / Number(previousBar.close) * 100 : null;
  const liveChange = selectedQuote?.close && Number(selectedQuote.close) > 0 ? Number(selectedQuote.last_price) - Number(selectedQuote.close) : null;
  const headlinePrice = hovered ? hovered.close : selectedQuote?.last_price ?? latest?.close;
  const headlineChange = hovered ? barChange : liveChange ?? barChange;
  const headlineChangePct = hovered ? barChangePct : liveChange !== null && selectedQuote?.close ? liveChange / Number(selectedQuote.close) * 100 : barChangePct;

  useEffect(() => { setSelectedId(selectedInstrumentId); }, [selectedInstrumentId]);

  const refreshQuotes = useCallback(async () => {
    try { setQuotes(await getJson<QuoteResponse>("/api/v1/market-data/quotes")); setQuoteError(""); }
    catch (e) { setQuoteError(e instanceof Error ? e.message : "Unable to load index quotes"); }
  }, []);

  const loadCandles = useCallback(async () => {
    if (!instrumentId) return;
    if (range === "CUSTOM" && (!customStart || !customEnd || customStart > customEnd)) {
      setChartError("Choose a valid custom start and end date."); return;
    }
    const requestId = ++chartRequestRef.current;
    setChartLoading(true); setChartError(""); setHovered(null); setCoverage(""); shouldFitContentRef.current = true; olderExhaustedRef.current = false; setCandles([]);
    try {
      const today = new Date();
      let from = range === "CUSTOM" ? customStart : rangeStart(range, interval, today);
      const to = range === "CUSTOM" ? customEnd : istDate(today);
      if (range === "1D") from = istDate(new Date(today.getTime() - 7 * 86400000));
      const todayIstDate = istDate(today);
      const [todayYear, todayMonth, todayDay] = todayIstDate.split("-").map(Number);
      if (interval === "1w" && (range === "1D" || range === "1W")) {
        const utcDay = new Date(Date.UTC(todayYear, todayMonth - 1, todayDay));
        const monday = new Date(Date.UTC(todayYear, todayMonth - 1, todayDay - ((utcDay.getUTCDay() + 6) % 7)));
        from = monday.toISOString().slice(0, 10);
      }
      if (interval === "1M" && ["1D", "1W"].includes(range)) {
        from = todayYear + "-" + String(todayMonth).padStart(2, "0") + "-01";
      }
      const params = new URLSearchParams({
        instrument_id: instrumentId, interval,
        start: toIsoIst(from), end: toIsoIst(to, true),
      });
      const result = await getJson<CandleResponse>(`/api/v1/market-data/history?${params.toString()}`);
      if (requestId !== chartRequestRef.current) return;
      // Normalize order at the UI boundary: the 1D view must use the most
      // recent trading session returned by Dhan, not assume provider array order.
      let next = [...result.candles].sort((a, b) => a.timestamp.localeCompare(b.timestamp));
      if (range === "1D" && interval !== "1w" && interval !== "1M" && next.length) {
        const latestTimestamp = next.reduce((latest, candle) =>
          candle.timestamp > latest ? candle.timestamp : latest, next[0].timestamp);
        const lastDate = istDate(new Date(latestTimestamp));
        next = next.filter(c => istDate(new Date(c.timestamp)) === lastDate);
      }
      setCandles(next);
      const coverageStart = result.available_history_start ? new Date(result.available_history_start).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
      const coverageEnd = result.available_history_end ? new Date(result.available_history_end).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
      const requestedStart = result.requested_history_start ? new Date(result.requested_history_start).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : from;
      const requestedEnd = result.requested_history_end ? new Date(result.requested_history_end).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : to;
      setCoverage(coverageStart && coverageEnd
        ? "Returned " + coverageStart + " – " + coverageEnd + " · requested " + requestedStart + " – " + requestedEnd + " · " + result.request_batches + " batches"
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
  }, [instrumentId, interval, range, customStart, customEnd]);

  useEffect(() => {
    void refreshQuotes();
    const timer = window.setInterval(() => void refreshQuotes(), 2000);
    return () => window.clearInterval(timer);
  }, [refreshQuotes]);
  useEffect(() => { void loadCandles(); }, [loadCandles]);

  useEffect(() => {
    if (!chartHost.current) return;
    const isLight = theme === "light";
    const chart = createChart(chartHost.current, {
      width: chartHost.current.clientWidth || 900, height: 460,
      layout: { background: { type: ColorType.Solid, color: isLight ? "#ffffff" : "#0b1421" }, textColor: isLight ? "#344054" : "#9aabc2", fontFamily: "Inter, system-ui, sans-serif" },
      grid: { vertLines: { color: isLight ? "#edf0f4" : "#1d2a3a" }, horzLines: { color: isLight ? "#edf0f4" : "#1d2a3a" } },
      rightPriceScale: { borderColor: isLight ? "#d9e0e8" : "#2b3a4d", scaleMargins: { top: 0.12, bottom: 0.12 } },
      timeScale: { borderColor: isLight ? "#d9e0e8" : "#2b3a4d", timeVisible: true, secondsVisible: false, rightOffset: 8, barSpacing: 9, minBarSpacing: 2, tickMarkFormatter: (time: any) => new Date(Number(time) * 1000).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) },
      localization: { locale: "en-IN", timeFormatter: (time: any) => new Date(Number(time) * 1000).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium" }) },
      crosshair: { mode: CrosshairMode.Normal, vertLine: { color: isLight ? "#667085" : "#8ca0b8", width: 1, style: 2, labelBackgroundColor: isLight ? "#344054" : "#30445d" }, horzLine: { color: isLight ? "#667085" : "#8ca0b8", width: 1, style: 2, labelBackgroundColor: isLight ? "#344054" : "#30445d" } },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
    });
    chartRef.current = chart;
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
      document.removeEventListener("fullscreenchange", onFullscreenChange);
      window.removeEventListener("resize", resizeChart);
      chart.remove(); chartRef.current = null; seriesRef.current = null;
    };
  }, [theme]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    if (seriesRef.current) { chart.removeSeries(seriesRef.current); seriesRef.current = null; }
    const common = { priceLineVisible: true, lastValueVisible: true, priceFormat: { type: "price", precision: 2, minMove: 0.05 } };
    if (mode === "candles") {
      seriesRef.current = chart.addSeries(CandlestickSeries, { ...common, upColor: "#26a69a", downColor: "#ef5350", borderUpColor: "#26a69a", borderDownColor: "#ef5350", wickUpColor: "#26a69a", wickDownColor: "#ef5350" });
    } else if (mode === "line") {
      seriesRef.current = chart.addSeries(LineSeries, { ...common, color: "#3b9eff", lineWidth: 2, crosshairMarkerVisible: true });
    } else {
      seriesRef.current = chart.addSeries(BarSeries, { ...common, upColor: "#26a69a", downColor: "#ef5350", openVisible: true, thinBars: false });
    }
    const current = seriesRef.current;
    const visibleRange = chart.timeScale().getVisibleRange();
    const chartData = candles.map(c => {
      const time = Math.floor(new Date(c.timestamp).getTime() / 1000);
      if (mode === "line") return { time, value: Number(c.close) };
      return { time, open: Number(c.open), high: Number(c.high), low: Number(c.low), close: Number(c.close) };
    });
    current.setData(chartData);
    if (lastPriceLineRef.current) {
      try { current.removePriceLine(lastPriceLineRef.current); } catch { /* previous series was removed */ }
      lastPriceLineRef.current = null;
    }
    // A range/timeframe change clears candles before the new response arrives.
    // Do not consume the fit-content request while the series is empty: doing so
    // preserves the previous (often very recent) viewport when older data arrives.
    if (candles.length === 0) {
      shouldFitContentRef.current = true;
    } else if (shouldFitContentRef.current || !visibleRange) {
      // fitContent alone can retain a stale time-scale window in some update
      // sequences. Explicitly set the logical window to the full new dataset
      // so 1D, multi-month and ALL selections all show their returned candles.
      chart.timeScale().fitContent();
      chart.timeScale().setVisibleLogicalRange({
        from: 0,
        to: Math.max(1, chartData.length),
      });
      shouldFitContentRef.current = false;
    } else {
      try { chart.timeScale().setVisibleRange(visibleRange); } catch { /* preserve prior viewport when possible */ }
    }
    const crosshair = (param: any) => {
      if (!param?.time || !param.seriesData) { setHovered(null); return; }
      const stamp = typeof param.time === "number" ? param.time : null;
      setHovered(stamp ? candleByTime.get(stamp) ?? null : null);
    };
    chart.subscribeCrosshairMove(crosshair);
    return () => chart.unsubscribeCrosshairMove(crosshair);
  }, [candles, mode, theme, latest, candleByTime]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || candles.length === 0) return;
    const onVisibleRange = async (logicalRange: any) => {
      if (!logicalRange || logicalRange.from > 5 || loadingOlderRef.current || olderExhaustedRef.current) return;
      const oldest = candles[0];
      const oldestDate = istDate(new Date(oldest.timestamp));
      const dailySource = interval === "1d" || interval === "1w" || interval === "1M";
      const maxDays = dailySource ? 365 : 90;
      const previousEnd = new Date(oldestDate + "T00:00:00+05:30");
      previousEnd.setDate(previousEnd.getDate() - 1);
      const endDate = istDate(previousEnd);
      const previousStart = new Date(endDate + "T00:00:00+05:30");
      previousStart.setDate(previousStart.getDate() - (maxDays - 1));
      let startDate = istDate(previousStart);
      const earliest = dailySource ? "1990-07-03" : istDate(new Date(new Date().setFullYear(new Date().getFullYear() - 5)));
      if (startDate < earliest) startDate = earliest;
      if (endDate < startDate || oldestDate <= earliest) { olderExhaustedRef.current = true; return; }
      loadingOlderRef.current = true;
      const requestId = chartRequestRef.current;
      setLoadingOlder(true);
      try {
        const params = new URLSearchParams({
          instrument_id: instrumentId, interval,
          start: toIsoIst(startDate), end: toIsoIst(endDate, true),
        });
        const result = await getJson<CandleResponse>("/api/v1/market-data/history?" + params.toString());
        if (requestId !== chartRequestRef.current) return;
        const olderCandles = result.candles.filter(c => new Date(c.timestamp).getTime() < new Date(oldest.timestamp).getTime());
        if (!olderCandles.length) {
          olderExhaustedRef.current = true;
          setChartError("Dhan has no earlier candles available for this instrument and timeframe.");
          return;
        }
        shouldFitContentRef.current = false;
        setCandles(current => {
          const merged = new Map(current.map(c => [c.timestamp, c]));
          olderCandles.forEach(c => merged.set(c.timestamp, c));
          return [...merged.values()].sort((a, b) => a.timestamp.localeCompare(b.timestamp));
        });
        const coverageStart = result.available_history_start ? new Date(result.available_history_start).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
        const coverageEnd = result.available_history_end ? new Date(result.available_history_end).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "";
        if (coverageStart && coverageEnd) setCoverage(coverageStart + " – " + coverageEnd + " · " + result.request_batches + " batches");
      } catch (error) {
        if (requestId === chartRequestRef.current) {
          olderExhaustedRef.current = true;
          setChartError(error instanceof Error ? error.message : "Unable to load older Dhan candles.");
        }
      } finally {
        loadingOlderRef.current = false;
        setLoadingOlder(false);
      }
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(onVisibleRange);
    return () => chart.timeScale().unsubscribeVisibleLogicalRangeChange(onVisibleRange);
  }, [candles, interval, instrumentId]);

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

  useEffect(() => {
    if (!pendingGoToDate || !candles.length || !chartRef.current) return;
    const from = Math.floor(new Date(pendingGoToDate + "T00:00:00+05:30").getTime() / 1000);
    const to = from + 86400;
    try {
      chartRef.current.timeScale().setVisibleRange({ from: from as any, to: to as any });
      setPendingGoToDate(null);
    } catch {
      setChartError("Dhan returned no candles around the selected historical date.");
      setPendingGoToDate(null);
    }
  }, [candles, pendingGoToDate, theme]);

  const onRefresh = async () => { setRefreshing(true); await Promise.all([refreshQuotes(), loadCandles()]); setRefreshing(false); };
  const setLatest = () => chartRef.current?.timeScale().scrollToRealTime();
  const resetView = () => chartRef.current?.timeScale().fitContent();
  const goToSelectedDate = () => {
    if (!goToDate) return;
    const target = new Date(goToDate + "T00:00:00+05:30");
    const from = new Date(target); from.setDate(from.getDate() - 7);
    const to = new Date(target); to.setDate(to.getDate() + 7);
    setCustomStart(istDate(from));
    setCustomEnd(istDate(to));
    setPendingGoToDate(goToDate);
    setRange("CUSTOM");
  };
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
    <div className="index-workspace-heading">
      <div><span className="eyebrow">FULL CHARTING WORKSPACE</span><h2>Trading Terminal</h2><p className="muted small">Choose a candle timeframe independently from the historical date range. Hover any candle for its OHLCV values.</p></div>
      <div className="index-feed-meta"><span className={quotes?.feed_status === "CONNECTED" ? "feed-state connected" : "feed-state"}><i />{quotes?.feed_status?.replace(/_/g, " ") ?? "CHECKING FEED"}</span><button className="refresh-button" onClick={() => void onRefresh()} disabled={refreshing}>{refreshing ? "Refreshing…" : "Refresh"}</button></div>
    </div>
    {quoteError && <div className="notice" role="alert">{quoteError}</div>}
    <div className="index-quote-grid">{(quotes?.quotes ?? []).map(item => {
      const q = item.quote, qAge = ageMs(q), isLive = quotes?.feed_status === "CONNECTED" && qAge !== null && qAge <= 5000;
      const historicalFallback = instrumentId === item.instrument_id ? latest?.close : null;
      const shownPrice = q?.last_price ?? historicalFallback;
      const diff = q?.close && Number(q.close) > 0 ? Number(q.last_price) - Number(q.close) : null;
      const pct = diff !== null ? diff / Number(q?.close) * 100 : null;
      return <button type="button" key={item.instrument_id} onClick={() => { setSelectedId(item.instrument_id); onInstrumentChange?.(item.instrument_id); }} className={`terminal-panel index-quote-card ${instrumentId === item.instrument_id ? "selected" : ""}`} aria-pressed={instrumentId === item.instrument_id}>
        <span className="index-quote-top"><span><span className="eyebrow">{item.exchange} INDEX</span><strong>{item.display_name || item.symbol}</strong></span><span className={isLive ? "quote-state live" : "quote-state"}><i />{isLive ? "LIVE" : q ? "STALE" : historicalFallback ? "LAST CLOSE" : "NO TICK"}</span></span>
        <span className="index-quote-price">{shownPrice !== null && shownPrice !== undefined ? `₹${fmt(shownPrice)}` : "—"}</span>
        <span className={diff !== null && diff >= 0 ? "live-change up" : "live-change down"}>{diff === null ? "Change unavailable" : `${diff >= 0 ? "+" : ""}${fmt(diff)} (${pct! >= 0 ? "+" : ""}${fmt(pct!)}%)`}</span>
        <span className="index-quote-footer">O {fmt(q?.open)} · H {fmt(q?.high)} · L {fmt(q?.low)} · Prev C {fmt(q?.close)}</span>
      </button>;
    })}{!quotes?.quotes.length && <div className="terminal-panel live-empty">Waiting for configured index quotes…</div>}</div>

    <div className="terminal-panel index-chart-panel">
      <div className="index-chart-heading">
        <div><span className="eyebrow">PRICE CHART · {selected?.exchange ?? "NSE"}</span><h2>{selected?.display_name ?? "NIFTY 50"} <span className="chart-instrument">{instrumentId}</span></h2>
          <div className="index-chart-price-row"><strong>{headlinePrice !== null && headlinePrice !== undefined ? `₹${fmt(headlinePrice)}` : "—"}</strong>
            <span className={headlineChange !== null && headlineChange >= 0 ? "up" : "down"}>{headlineChange === null ? "Change unavailable" : `${headlineChange >= 0 ? "+" : ""}${fmt(headlineChange)} (${headlineChangePct! >= 0 ? "+" : ""}${fmt(headlineChangePct!)}%)`}</span></div>
        </div><span className={live ? "quote-state live" : "quote-state"}><i />{live ? "LIVE QUOTE" : selectedQuote ? "LAST TICK · STALE" : "WAITING FOR TICK"}</span>
      </div>
      <div className="index-chart-toolbar">
        <div className="chart-control-group"><span>TIMEFRAME</span>{intervals.map(value => <button key={value} className={interval === value ? "chart-chip active" : "chart-chip"} onClick={() => setInterval(value)}>{value.toUpperCase()}</button>)}</div>
        <div className="chart-control-group chart-mode-group"><span>CHART</span><button className={mode === "candles" ? "chart-chip active" : "chart-chip"} onClick={() => setMode("candles")}>Candles</button><button className={mode === "line" ? "chart-chip active" : "chart-chip"} onClick={() => setMode("line")}>Line</button><button className={mode === "bars" ? "chart-chip active" : "chart-chip"} onClick={() => setMode("bars")}>OHLC</button></div>
        <div className="chart-control-group"><span>DISPLAY</span><button className="chart-chip" onClick={() => setTheme(v => v === "dark" ? "light" : "dark")}>{theme === "dark" ? "Light theme" : "Dark theme"}</button><button className="chart-chip" onClick={resetView}>Reset view</button><button className="chart-chip" onClick={() => chartRef.current?.priceScale("right").applyOptions({ autoScale: true })}>Auto scale</button><button className="chart-chip" onClick={setLatest}>Latest</button><button className="chart-chip" onClick={() => void toggleFullscreen()}>Full screen</button></div>
      </div>
      <div className="chart-hover-readout">
        <strong>{selected?.display_name ?? "NIFTY 50"} · NSE</strong><span>{activeBar ? new Date(activeBar.timestamp).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium" }) + " IST" : "Move crosshair over a candle"}</span>
        <span>O <b>{fmt(activeBar?.open)}</b></span><span>H <b>{fmt(activeBar?.high)}</b></span><span>L <b>{fmt(activeBar?.low)}</b></span><span>C <b>{fmt(activeBar?.close)}</b></span><span>Vol <b>{fmt(activeBar?.volume, 0)}</b></span>
      </div>
      {chartLoading && <div className="chart-message">Loading genuine {interval.toUpperCase()} candles from DhanHQ…</div>}{loadingOlder && <div className="chart-message">Loading older historical candles…</div>}
      {chartError && !chartLoading && <div className="chart-error" role="alert">{chartError}</div>}
      <div className={`index-chart-canvas ${theme}`} ref={chartHost} />
      <div className="index-chart-toolbar range-toolbar">
        <div className="chart-control-group"><span>DATE RANGE</span>{ranges.map(value => <button key={value} className={range === value ? "chart-chip active" : "chart-chip"} onClick={() => setRange(value)}>{value}</button>)}</div>
        {range === "CUSTOM" && <div className="chart-control-group custom-date-controls"><label>From <input type="date" value={customStart} max={customEnd} onChange={e => setCustomStart(e.target.value)} /></label><label>To <input type="date" value={customEnd} min={customStart} max={istDate(new Date())} onChange={e => setCustomEnd(e.target.value)} /></label><button className="chart-chip active" onClick={() => void loadCandles()}>Apply</button></div>}
      </div>
      <div className="chart-navigation-footer"><div className="chart-control-group"><label>Go to date <input type="date" value={goToDate} onChange={e => setGoToDate(e.target.value)} /></label><button className="chart-chip" onClick={goToSelectedDate}>Go</button></div><span>{candles.length.toLocaleString("en-IN")} bars · {interval.toUpperCase()} · Dhan historical API · IST</span><span>{coverage ? "Coverage: " + coverage : ""}</span><span>{chartUpdated ? `Updated ${chartUpdated.toLocaleTimeString("en-IN")}` : "Not loaded"}</span></div>
    </div>
    <div className="terminal-panel index-candle-table"><div className="panel-heading"><div><span className="eyebrow">RECENT BAR DATA</span><h3>Latest candles</h3></div><span className="muted tiny">Latest 12 returned candles</span></div><div className="table-scroll"><table className="data-table"><thead><tr><th>Time (IST)</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th></tr></thead><tbody>{candles.slice(-12).reverse().map(c => <tr key={c.timestamp}><td>{new Date(c.timestamp).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}</td><td>{fmt(c.open)}</td><td>{fmt(c.high)}</td><td>{fmt(c.low)}</td><td className={Number(c.close) >= Number(c.open) ? "up" : "down"}>{fmt(c.close)}</td><td>{fmt(c.volume, 0)}</td></tr>)}{!candles.length && <tr><td colSpan={6} className="empty-cell">No candles returned for this selection.</td></tr>}</tbody></table></div></div>
    <p className="footnote">Historical candles are fetched from DhanHQ using the operator-verified index mapping. The chart never generates placeholder prices. Intraday retention is subject to Dhan's current API availability and account permissions. Charting powered by <a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a>. Live order execution is not part of this screen.</p>
  </section>;
}
