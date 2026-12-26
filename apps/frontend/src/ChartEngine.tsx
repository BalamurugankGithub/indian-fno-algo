import {
  forwardRef, useEffect, useImperativeHandle, useRef,
} from "react";
import {
  createChart, CandlestickSeries, LineSeries, BarSeries, ColorType, CrosshairMode,
  type IChartApi, type Time,
} from "lightweight-charts";
import type { ChartBar, ChartEngineTheme, ChartInstrumentConfig, ChartMode, ChartRange } from "./chartTypes";

export type ChartEngineHandle = {
  zoomTimeScale: (factor: number) => void;
  fitContent: () => void;
  scrollToLatest: () => void;
  autoScale: () => void;
  enterFullscreen: () => Promise<void>;
  toggleFullscreen: () => Promise<void>;
};

type Props = {
  bars: ChartBar[];
  config: ChartInstrumentConfig;
  mode: ChartMode;
  theme: ChartEngineTheme;
  range: ChartRange;
  interval: string;
  priceLine?: number | null;
  priceLineTitle?: string;
  onCrosshairMove?: (bar: ChartBar | null) => void;
};

const paletteFor = (theme: ChartEngineTheme) => theme === "light"
  ? { background: "#ffffff", text: "#344054", grid: "#edf0f4", border: "#d9e0e8", crosshair: "#667085", label: "#344054" }
  : theme === "midnight"
    ? { background: "#11152b", text: "#b5bfd8", grid: "#252b49", border: "#343b5d", crosshair: "#a5b4fc", label: "#252b49" }
    : { background: "#0b1421", text: "#9aabc2", grid: "#1d2a3a", border: "#2b3a4d", crosshair: "#8ca0b8", label: "#30445d" };

const ChartEngine = forwardRef<ChartEngineHandle, Props>(function ChartEngine({
  bars, config, mode, theme, range, interval, priceLine, priceLineTitle = "LTP", onCrosshairMove,
}, ref) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<any>(null);
  const priceLineRef = useRef<any>(null);
  const barsRef = useRef(bars);
  const callbackRef = useRef(onCrosshairMove);
  const fitRequestedRef = useRef(true);
  const displayRef = useRef({ range, timezone: config.timezone });
  displayRef.current = { range, timezone: config.timezone };
  barsRef.current = bars;
  callbackRef.current = onCrosshairMove;

  const resize = () => {
    const host = hostRef.current;
    const chart = chartRef.current;
    if (host && chart && host.clientWidth > 0 && host.clientHeight > 0) {
      chart.resize(Math.floor(host.clientWidth), Math.floor(host.clientHeight));
    }
  };

  const enterFullscreen = async () => {
    const panel = hostRef.current?.closest(".index-chart-panel, .market-chart-panel");
    if (panel && !document.fullscreenElement) await panel.requestFullscreen({ navigationUI: "hide" });
    window.requestAnimationFrame(resize);
  };

  const toggleFullscreen = async () => {
    const panel = hostRef.current?.closest(".index-chart-panel, .market-chart-panel");
    if (!panel) return;
    if (document.fullscreenElement) await document.exitFullscreen();
    else await panel.requestFullscreen({ navigationUI: "hide" });
    window.requestAnimationFrame(resize);
  };

  useImperativeHandle(ref, () => ({
    zoomTimeScale(factor) {
      const scale = chartRef.current?.timeScale();
      const visible = scale?.getVisibleLogicalRange();
      if (!scale || !visible) return;
      const center = (visible.from + visible.to) / 2;
      const span = Math.max(2, Math.min(barsRef.current.length || 2, (visible.to - visible.from) * factor));
      scale.setVisibleLogicalRange({ from: center - span / 2, to: center + span / 2 });
    },
    fitContent: () => chartRef.current?.timeScale().fitContent(),
    scrollToLatest: () => chartRef.current?.timeScale().scrollToRealTime(),
    autoScale: () => chartRef.current?.priceScale("right").applyOptions({ autoScale: true }),
    enterFullscreen,
    toggleFullscreen,
  }));

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const palette = paletteFor(theme);
    const chart = createChart(host, {
      width: host.clientWidth || 900,
      height: 460,
      layout: { background: { type: ColorType.Solid, color: palette.background }, textColor: palette.text, fontFamily: "Inter, system-ui, sans-serif" },
      grid: { vertLines: { color: palette.grid }, horzLines: { color: palette.grid } },
      rightPriceScale: { borderColor: palette.border, autoScale: true, scaleMargins: { top: 0.12, bottom: 0.12 } },
      timeScale: {
        borderColor: palette.border, timeVisible: true, secondsVisible: false, rightOffset: 8, barSpacing: 9, minBarSpacing: 0.1,
        tickMarkFormatter: (time: Time) => {
          const value = new Date(Number(time) * 1000);
          if (displayRef.current.range === "1D") return value.toLocaleTimeString("en-IN", { timeZone: displayRef.current.timezone, hour: "2-digit", minute: "2-digit" });
          if (displayRef.current.range === "1W") return value.toLocaleString("en-IN", { timeZone: displayRef.current.timezone, weekday: "short", hour: "2-digit", minute: "2-digit" });
          if (["1M", "3M"].includes(displayRef.current.range)) return value.toLocaleDateString("en-IN", { timeZone: displayRef.current.timezone, day: "2-digit", month: "short" });
          if (["6M", "1Y"].includes(displayRef.current.range)) return value.toLocaleDateString("en-IN", { timeZone: displayRef.current.timezone, day: "2-digit", month: "short", year: "2-digit" });
          return value.toLocaleDateString("en-IN", { timeZone: displayRef.current.timezone, month: "short", year: "2-digit" });
        },
      },
      localization: { locale: "en-IN", timeFormatter: (time: Time) => new Date(Number(time) * 1000).toLocaleString("en-IN", { timeZone: displayRef.current.timezone, dateStyle: "medium", timeStyle: "medium" }) },
      crosshair: { mode: CrosshairMode.Normal, vertLine: { color: palette.crosshair, width: 1, style: 2, labelBackgroundColor: palette.label }, horzLine: { color: palette.crosshair, width: 1, style: 2, labelVisible: true, labelBackgroundColor: palette.label } },
      handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: { time: true, price: true }, mouseWheel: true, pinch: true },
    });
    chartRef.current = chart;

    const routeAxisWheel = (event: WheelEvent) => {
      const rect = host.getBoundingClientRect();
      const overPriceAxis = event.clientX >= rect.right - 90 && event.clientY < rect.bottom - 38;
      const overTimeAxis = event.clientY >= rect.bottom - 38 && event.clientX < rect.right - 90;
      const factor = Math.exp(Math.max(-2, Math.min(2, event.deltaY * 0.0015)));
      if (overPriceAxis) {
        const scale = chart.priceScale("right");
        const visible = scale.getVisibleRange();
        if (!visible) return;
        event.preventDefault(); event.stopImmediatePropagation();
        const center = (visible.from + visible.to) / 2;
        const half = Math.max(0.000001, (visible.to - visible.from) * factor / 2);
        scale.setVisibleRange({ from: center - half, to: center + half });
      } else if (overTimeAxis) {
        const scale = chart.timeScale();
        const visible = scale.getVisibleLogicalRange();
        if (!visible) return;
        event.preventDefault(); event.stopImmediatePropagation();
        const center = (visible.from + visible.to) / 2;
        const half = Math.max(0.5, (visible.to - visible.from) * factor / 2);
        scale.setVisibleLogicalRange({ from: center - half, to: center + half });
      }
    };
    host.addEventListener("wheel", routeAxisWheel, { capture: true, passive: false });
    const observer = new ResizeObserver(resize);
    observer.observe(host);
    const onFullscreenChange = () => window.requestAnimationFrame(resize);
    document.addEventListener("fullscreenchange", onFullscreenChange);
    window.addEventListener("resize", resize);
    window.requestAnimationFrame(resize);

    return () => {
      observer.disconnect();
      host.removeEventListener("wheel", routeAxisWheel, true);
      document.removeEventListener("fullscreenchange", onFullscreenChange);
      window.removeEventListener("resize", resize);
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      priceLineRef.current = null;
    };
  }, [theme]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.timeScale().applyOptions({ timeVisible: interval !== "1d" && (range === "1D" || range === "1W") });
  }, [range, interval, theme, config.timezone]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    if (seriesRef.current) { chart.removeSeries(seriesRef.current); seriesRef.current = null; }
    const common = { priceLineVisible: true, lastValueVisible: true, priceFormat: { type: "price" as const, precision: config.priceFormat.precision, minMove: config.priceFormat.minMove } };
    if (mode === "candles") {
      seriesRef.current = chart.addSeries(CandlestickSeries, { ...common, upColor: "#26a69a", downColor: "#ef5350", borderUpColor: "#26a69a", borderDownColor: "#ef5350", wickUpColor: "#26a69a", wickDownColor: "#ef5350" });
    } else if (mode === "ohlc") {
      seriesRef.current = chart.addSeries(BarSeries, { ...common, upColor: "#26a69a", downColor: "#ef5350" });
    } else {
      seriesRef.current = chart.addSeries(LineSeries, { ...common, color: "#3b9eff", lineWidth: 2, crosshairMarkerVisible: true });
    }
    const series = seriesRef.current;
    const chartData = mode === "line"
      ? bars.map(bar => ({ time: bar.time as Time, value: bar.close }))
      : bars.map(bar => ({ time: bar.time as Time, open: bar.open, high: bar.high, low: bar.low, close: bar.close }));
    series.setData(chartData as never);
    if (bars.length === 0) fitRequestedRef.current = true;
    else if (fitRequestedRef.current) { chart.timeScale().fitContent(); fitRequestedRef.current = false; }

    const crosshair = (param: any) => {
      if (typeof param?.time !== "number") { callbackRef.current?.(null); return; }
      const match = barsRef.current.find(bar => bar.time === param.time) ?? null;
      callbackRef.current?.(match);
    };
    chart.subscribeCrosshairMove(crosshair);
    return () => chart.unsubscribeCrosshairMove(crosshair);
  }, [bars, mode, theme, config]);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    if (priceLineRef.current) {
      try { series.removePriceLine(priceLineRef.current); } catch { /* series replaced */ }
      priceLineRef.current = null;
    }
    if (priceLine !== null && priceLine !== undefined && Number.isFinite(priceLine)) {
      priceLineRef.current = series.createPriceLine({ price: priceLine, color: "#e3b341", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: priceLineTitle });
    }
  }, [priceLine, priceLineTitle, mode, theme]);

  return <div className={`market-chart-canvas index-chart-canvas ${theme}`} ref={hostRef} />;
});

export default ChartEngine;
