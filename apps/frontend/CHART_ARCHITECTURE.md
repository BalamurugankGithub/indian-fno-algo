# Frontend chart architecture

The chart implementation is split into reusable presentation/engine layers and instrument-specific orchestration.

## Layers

- `ChartEngine.tsx`: owns the Lightweight Charts instance and series lifecycle, resize/fullscreen, crosshair, price/time scales, wheel routing, zoom and autoscale. It does not call a broker API.
- `ChartToolbar.tsx`: shared line/terminal mode, timeframe, date-range, zoom and display controls. Available controls are driven by the instrument configuration.
- `ChartHoverReadout.tsx`: shared crosshair OHLC/value and timestamp readout.
- `chartTypes.ts`: provider-neutral chart bars, modes, ranges and instrument configuration contracts.
- `chartData.ts`: converts provider candle records into sorted, validated epoch-second `ChartBar` records.
- `chartConfigurations.ts`: declarative capabilities and price formatting for each instrument.
- `IndexChartWorkspace.tsx`: NIFTY screen/controller. It requests Dhan data, applies NIFTY range rules, calculates the NIFTY headline and composes the shared chart components.

## Adding another instrument

1. Add an instrument configuration with its ID, display name, exchange, precision/tick size, supported modes, intervals, ranges and timezone.
2. Add a data adapter for that instrument/provider if its API response differs; normalize its candles to `ChartBar[]`.
3. Compose `ChartEngine`, `ChartToolbar` and `ChartHoverReadout` in the instrument workspace.
4. Keep instrument-specific quote freshness, expiry/contract selection and API rules outside the chart engine.

Option CE/PE charts must use the selected option contract's own historical premium candles and live premium ticks. Underlying index candles must never be substituted for option premium data.

## Extension points

Indicators and drawing tools should be separate plugins/layers that consume the normalized time series and add series/panes to the engine through a controlled extension API. They should not be implemented inside an instrument workspace. The current refactor establishes the common data/configuration boundary; indicator plugins and a multi-pane extension API are future work.
