import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
import hmac
import os
from zoneinfo import ZoneInfo
from pydantic import BaseModel, Field
from decimal import Decimal

import psycopg
import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from app.contracts.market_data import CandleInterval
from app.contracts.contract_selection import OptionContractSelectionRequest
from app.contracts.market_data_replay import PaperMarketDataReplayRequest
from app.providers.replay import PostgresCandleReplayProvider
from app.providers.registry import MarketDataProviderRegistry
from app.providers.dhan import DhanSettings
from app.providers.dhan_live_feed import DhanMarketFeedRunner
from app.providers.dhan_historical import (normalize_chart_payload, aggregate_candles, split_date_range, DHAN_CHARTS_URL, INTRADAY_HISTORY_YEARS, INTRADAY_REQUEST_WINDOW_DAYS, DAILY_REQUEST_WINDOW_DAYS, NIFTY_HISTORY_START)
from app.ingestion.dhan_candle_worker import DhanCandleIngestionWorker
from app.ingestion.dhan_paper_quote_worker import DhanPaperQuoteWorker
from app.contracts.backtesting import BacktestRequest, ConfluenceBacktestRequest, ConfluenceWalkForwardRequest
from app.contracts.derivative_backtesting import DerivativeBacktestRequest, ConfluenceDerivativeBacktestRequest
from app.contracts.strategy_signals import StrategySignalRequest, ConfluenceStrategyRequest
from app.contracts.risk import PositionSizingRequest
from app.contracts.paper_trading import (
    PaperAccountCreate,
    PaperEntryOrderRequest,
    PaperRiskPreviewRequest,
    PaperExitOrderRequest,
    PaperCandleProcessRequest,
    PaperQuoteProcessRequest,
    PaperQuoteExecutionToggle,
)
from app.risk.position_sizing import calculate_position_size
from app.backtesting.engine import run_ema_crossover_backtest
from app.backtesting.confluence import run_confluence_backtest
from app.backtesting.confluence_walk_forward import run_confluence_walk_forward
from app.backtesting.confluence_derivatives import run_confluence_derivative_backtest
from app.backtesting.derivatives import run_long_option_backtest
from app.strategies.ema_crossover import generate_ema_crossover_signals
from app.strategies.confluence import generate_confluence_signals
from app.contracts.indicators import IndicatorCalculationRequest
from app.indicators.technical import calculate_technical_indicators
from app.ingestion.csv_candles import parse_candle_csv
from app.ingestion.contract_master import parse_contract_master_csv
from app.ingestion.nse_fo_contract_master import (
    decompress_nse_contract_master, parse_nse_fo_contract_master,
)
from app.storage.nse_fo_contract_master import NseFoContractMasterRepository
from app.ingestion.nse_fo_bhavcopy import parse_nse_bhavcopy_zip, BhavCopyError, MAX_COMPRESSED_BYTES
from app.storage.nse_fo_bhavcopy import NseBhavCopyRepository
from app.ingestion.provider_instrument_master import parse_provider_instrument_master
from app.storage.provider_instrument_master import ProviderInstrumentMasterRepository
from app.ingestion.dhan_instrument_master import fetch_dhan_instrument_master, DhanInstrumentMasterError, DHAN_COMPACT_MASTER_URL
from app.storage.postgres_candles import PostgresCandleRepository
from app.storage.provider_mappings import ProviderInstrumentMappingRepository
from app.storage.database_inventory import get_database_inventory
from app.storage.paper_trading import PaperTradingRepository
from app.universe import get_enabled_underlyings, get_live_feed_underlyings, load_universe
from app.jobs.contract_lifecycle import daily_contract_lifecycle_scheduler
from app.jobs.dhan_master_refresh import daily_dhan_master_refresh_scheduler

class ProviderInstrumentReviewRequest(BaseModel):
    row_numbers: list[int] = Field(min_length=1, max_length=5000)
    rationale: str = Field(min_length=10, max_length=1000)
    acknowledge_unsigned_source: bool = False

class ProviderIndexMappingSelection(BaseModel):
    row_number: int = Field(ge=2)
    instrument_id: str = Field(min_length=1, max_length=100)


class ProviderIndexMappingReviewRequest(BaseModel):
    selections: list[ProviderIndexMappingSelection] = Field(min_length=1, max_length=10)
    rationale: str = Field(min_length=10, max_length=1000)
    acknowledge_unsigned_source: bool = False


class LiveOptionChainRequest(BaseModel):
    underlying: str = Field(min_length=1, max_length=20)
    expiry_date: date
    strikes_each_side: int = Field(default=5, ge=1, le=25)


class ProviderInstrumentRevocationRequest(BaseModel):
    provider_id: str = Field(min_length=1, max_length=40)
    instrument_id: str = Field(min_length=1, max_length=100)
    rationale: str = Field(min_length=10, max_length=1000)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start independently configurable reference-data maintenance tasks."""
    tasks = []
    feed_runner = None
    candle_worker = None
    paper_quote_worker = None
    try:
        await asyncio.to_thread(
            PostgresCandleRepository().ensure_index_instruments,
            get_enabled_underlyings(),
        )
        app.state.index_instrument_seed_error = None
    except Exception as exc:
        app.state.index_instrument_seed_error = type(exc).__name__
    dhan_settings = DhanSettings.from_env()
    if dhan_settings.auto_start:
        feed_runner = DhanMarketFeedRunner(settings=dhan_settings)
        try:
            feed_started = await asyncio.to_thread(feed_runner.start)
            if feed_started:
                candle_worker = DhanCandleIngestionWorker(feed_runner)
                candle_worker.start()
                quote_auto_start = os.getenv(
                    "DHAN_PAPER_QUOTE_EXECUTION_AUTO_START", "false"
                ).strip().lower() in {"1", "true", "yes", "on"}
                if quote_auto_start:
                    try:
                        paper_quote_worker = DhanPaperQuoteWorker(feed_runner)
                        paper_quote_worker.start()
                    except Exception as exc:
                        app.state.dhan_paper_quote_worker_start_error = type(exc).__name__
        except Exception as exc:
            message = str(exc)
            if dhan_settings.access_token:
                message = message.replace(dhan_settings.access_token, "[REDACTED]")
            if dhan_settings.client_id:
                message = message.replace(dhan_settings.client_id, "[REDACTED]")
            app.state.dhan_feed_start_error = message[:500]
    app.state.dhan_feed_runner = feed_runner
    app.state.dhan_candle_worker = candle_worker
    app.state.dhan_paper_quote_worker = paper_quote_worker

    contract_enabled = os.getenv(
        "CONTRACT_LIFECYCLE_AUTO_MAINTENANCE_ENABLED", "false"
    ).strip().lower()
    dhan_master_enabled = os.getenv(
        "DHAN_MASTER_AUTO_REFRESH_ENABLED", "false"
    ).strip().lower()
    if contract_enabled in {"1", "true", "yes", "on"}:
        tasks.append(asyncio.create_task(daily_contract_lifecycle_scheduler()))
    if dhan_master_enabled in {"1", "true", "yes", "on"}:
        tasks.append(asyncio.create_task(daily_dhan_master_refresh_scheduler()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if feed_runner is not None:
            await asyncio.to_thread(feed_runner.stop)
        if paper_quote_worker is not None:
            await asyncio.to_thread(paper_quote_worker.stop)
        if candle_worker is not None:
            await asyncio.to_thread(candle_worker.stop)
        app.state.dhan_feed_runner = None
        app.state.dhan_candle_worker = None
        app.state.dhan_paper_quote_worker = None
        app.state.dhan_feed_start_error = None
        app.state.dhan_paper_quote_worker_start_error = None


app = FastAPI(
    title="Indian F&O Quant Engine",
    version="0.4.0",
    description="Quantitative calculations and backtesting API. No live order execution.",
    lifespan=lifespan,
)


@app.get("/api/v1/providers/status")
def provider_status() -> dict:
    """Expose non-secret readiness for configured market-data providers."""
    dhan = DhanSettings.from_env()
    runner = getattr(app.state, "dhan_feed_runner", None)
    feed_status = (
        runner.status() if runner is not None else {
            "provider_id": "DHAN",
            "status": (
                dhan.readiness if not dhan.enabled or not dhan.credentials_ready
                else ("AUTO_START_DISABLED" if not dhan.auto_start else "NOT_STARTED")
            ),
            "readiness": dhan.readiness,
            "auto_start_enabled": dhan.auto_start,
            "credentials_exposed": False,
            "order_execution": "DISABLED",
        }
    )
    candle_worker = getattr(app.state, "dhan_candle_worker", None)
    feed_status["candle_ingestion"] = (
        candle_worker.status() if candle_worker is not None
        else {"status": "NOT_RUNNING"}
    )
    paper_quote_worker = getattr(app.state, "dhan_paper_quote_worker", None)
    feed_status["paper_quote_execution"] = (
        paper_quote_worker.status() if paper_quote_worker is not None
        else {"status": "NOT_RUNNING"}
    )
    quote_worker_start_error = getattr(app.state, "dhan_paper_quote_worker_start_error", None)
    if quote_worker_start_error:
        feed_status["paper_quote_execution"] = {
            "status": "STARTUP_ERROR", "error_type": quote_worker_start_error,
        }
    start_error = getattr(app.state, "dhan_feed_start_error", None)
    if start_error:
        feed_status["status"] = "STARTUP_ERROR"
        feed_status["startup_error"] = start_error
    return {
        "providers": [
            {
                "provider_id": "DHAN",
                "enabled": dhan.enabled,
                "readiness": dhan.readiness,
                "credentials_ready": dhan.credentials_ready,
                "can_connect": dhan.credentials_ready and dhan.auto_start,
                "auto_start_enabled": dhan.auto_start,
                "live_connection_implemented": True,
                "feed": feed_status,
            },
            {
                "provider_id": "POSTGRES_REPLAY",
                "enabled": True,
                "readiness": "AVAILABLE",
                "credentials_ready": False,
                "can_connect": False,
                "live_connection_implemented": False,
                "provider_type": "HISTORICAL_REPLAY",
            },
        ],
        "live_order_execution": "DISABLED",
    }



@app.get("/api/v1/market-data/quotes")
def latest_market_quotes() -> dict:
    """Return latest verified live ticks for configured underlyings only."""
    underlyings = get_enabled_underlyings()
    runner = getattr(app.state, "dhan_feed_runner", None)
    feed = runner.status() if runner is not None else {"status": "NOT_CONNECTED"}
    ticks = runner.latest_ticks() if runner is not None else []
    by_id = {item["instrument_id"]: item for item in ticks}
    quotes = []
    for underlying in underlyings:
        instrument_id = f"{underlying.exchange}:{underlying.symbol}:INDEX"
        quotes.append({
            "instrument_id": instrument_id,
            "symbol": underlying.symbol,
            "display_name": underlying.display_name,
            "exchange": underlying.exchange,
            "quote": by_id.get(instrument_id),
        })
    return {
        "provider_id": "DHAN",
        "feed_status": feed.get("status", "UNKNOWN"),
        "market_data_status": feed.get("market_data_status", "UNKNOWN"),
        "subscription_mode": feed.get("subscription_mode", "UNKNOWN"),
        "connection_count": feed.get("connection_count", 0),
        "reconnect_count": feed.get("reconnect_count", 0),
        "accepted_ticks": feed.get("accepted_ticks", 0),
        "rejected_packets": feed.get("rejected_packets", 0),
        "last_message_at": feed.get("last_message_at"),
        "last_accepted_tick_at": feed.get("last_accepted_tick_at"),
        "last_error": feed.get("last_error"),
        "quotes": quotes,
        "live_order_execution": "DISABLED",
    }

def _option_chain_snapshot(underlying: str, expiry_date: date) -> dict:
    runner = getattr(app.state, "dhan_feed_runner", None)
    if runner is None or runner.status().get("status") != "CONNECTED":
        raise HTTPException(status_code=503, detail="Dhan market feed is not connected")
    enabled = {item.symbol for item in get_enabled_underlyings()}
    symbol = underlying.strip().upper()
    if symbol not in enabled:
        raise HTTPException(status_code=404, detail="Unknown or disabled underlying")
    subscribed_ids = runner.option_chain_instrument_ids
    if not subscribed_ids:
        raise HTTPException(status_code=409, detail="Select an expiry to subscribe to its option chain")
    try:
        contracts = PostgresCandleRepository().list_contracts(
            underlying=symbol, expiry=expiry_date.isoformat(), instrument_type="OPTION"
        )
    except (RuntimeError, psycopg.Error) as exc:
        raise HTTPException(status_code=503, detail="Option-chain contract lookup failed") from exc
    selected = [item for item in contracts if item["instrument_id"] in subscribed_ids]
    if not selected:
        raise HTTPException(status_code=409, detail="No option contracts are subscribed for this expiry")
    ticks = {item["instrument_id"]: item for item in runner.latest_ticks()}
    grouped: dict[Decimal, dict] = {}
    for contract in selected:
        strike = Decimal(contract["strike_price"])
        row = grouped.setdefault(strike, {"strike_price": str(strike), "CE": None, "PE": None})
        side = contract["option_type"]
        quote = ticks.get(contract["instrument_id"])
        row[side] = {
            "instrument_id": contract["instrument_id"],
            "trading_symbol": contract["trading_symbol"],
            "lot_size": contract["lot_size"],
            "ltp": quote.get("last_price") if quote else None,
            "bid": quote.get("bid_price") if quote else None,
            "ask": quote.get("ask_price") if quote else None,
            "volume": quote.get("cumulative_volume") if quote else None,
            "open_interest": quote.get("open_interest") if quote else None,
            "received_at": quote.get("received_at") if quote else None,
        }
    return {
        "underlying": symbol,
        "expiry_date": expiry_date.isoformat(),
        "strikes": [grouped[key] for key in sorted(grouped)],
        "subscribed_contracts": len(selected),
        "live_order_execution": "DISABLED",
    }


@app.post("/api/v1/market-data/option-chain/subscribe")
def subscribe_live_option_chain(request: LiveOptionChainRequest) -> dict:
    """Subscribe only to the selected expiry's strikes nearest the live index price."""
    underlying = request.underlying.strip().upper()
    enabled = {item.symbol for item in get_enabled_underlyings()}
    if underlying not in enabled:
        raise HTTPException(status_code=404, detail="Unknown or disabled underlying")
    runner = getattr(app.state, "dhan_feed_runner", None)
    if runner is None or runner.status().get("status") != "CONNECTED":
        raise HTTPException(status_code=503, detail="Dhan market feed is not connected")
    index_id = f"{next(item.exchange for item in get_enabled_underlyings() if item.symbol == underlying)}:{underlying}:INDEX"
    index_tick = next(
        (item for item in runner.latest_ticks() if item["instrument_id"] == index_id), None
    )
    if not index_tick:
        raise HTTPException(status_code=409, detail="Waiting for a fresh verified live index tick")
    received_at = index_tick.get("received_at")
    if not received_at:
        raise HTTPException(status_code=409, detail="Index tick has no trusted local receipt timestamp")
    try:
        received = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Index tick receipt timestamp is invalid") from exc
    if received.tzinfo is None or (datetime.now(received.tzinfo) - received).total_seconds() > 5:
        raise HTTPException(status_code=409, detail="Index quote is stale; option-chain subscription was not changed")
    spot = Decimal(str(index_tick["last_price"]))
    try:
        contracts = PostgresCandleRepository().list_contracts(
            underlying=underlying, expiry=request.expiry_date.isoformat(), instrument_type="OPTION"
        )
    except (RuntimeError, psycopg.Error) as exc:
        raise HTTPException(status_code=503, detail="Option-chain contract lookup failed") from exc
    if not contracts:
        raise HTTPException(status_code=404, detail="No active canonical option contracts exist for this expiry")
    strikes = sorted({Decimal(item["strike_price"]) for item in contracts})
    nearest = sorted(strikes, key=lambda strike: (abs(strike - spot), strike))
    selected_strikes = set(nearest[: 2 * request.strikes_each_side + 1])
    selected_contracts = [
        item for item in contracts if Decimal(item["strike_price"]) in selected_strikes
    ]
    instrument_ids = {item["instrument_id"] for item in selected_contracts}
    if not instrument_ids:
        raise HTTPException(status_code=404, detail="No option contracts matched the requested strike range")
    try:
        subscribed = runner.set_option_chain_instruments(instrument_ids)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "status": "SUBSCRIBED",
        "underlying": underlying,
        "expiry_date": request.expiry_date.isoformat(),
        "spot_price": str(spot),
        "strike_count": len(selected_strikes),
        "subscribed_contracts": len(subscribed),
        "subscription_limit": DhanMarketFeedRunner.MAX_SUBSCRIPTIONS,
        "live_order_execution": "DISABLED",
    }


@app.get("/api/v1/market-data/option-chain")
def get_live_option_chain(underlying: str, expiry_date: date) -> dict:
    """Return live bid/ask/LTP/OI/volume for the currently subscribed expiry."""
    return _option_chain_snapshot(underlying, expiry_date)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP", "service": "trading-engine", "mode": "development"}


@app.get("/api/v1/universe/underlyings")
def list_underlyings() -> dict:
    """Return the configured, enabled trading underlyings."""
    return {
        "schema_version": 1,
        "underlyings": [item.model_dump(mode="json") for item in get_enabled_underlyings()],
    }


def _market_data_replay_provider():
    """Resolve the configured historical replay adapter through the registry."""
    provider = PostgresCandleReplayProvider()
    registry = MarketDataProviderRegistry()
    registry.register(provider)
    return registry.get(provider.provider_id)


def _enabled_index_ids() -> set[str]:
    return {f"{item.exchange}:{item.symbol}:INDEX" for item in get_enabled_underlyings()}


def _registered_instrument_ids() -> set[str]:
    """IDs available for historical reads, including inactive derivative contracts."""
    index_ids = _enabled_index_ids()
    try:
        return PostgresCandleRepository().get_registered_instrument_ids(get_enabled_underlyings())
    except (RuntimeError, psycopg.Error):
        return index_ids


def _allowed_instrument_ids() -> set[str]:
    index_ids = _enabled_index_ids()
    try:
        return PostgresCandleRepository().get_active_instrument_ids(get_enabled_underlyings())
    except (RuntimeError, psycopg.Error):
        # Keep validation-only index CSV workflows usable without a database.
        # Derivative IDs remain unavailable until their registry can be checked.
        return index_ids


@app.post("/api/v1/market-data/import/validate")
async def validate_market_data_csv(request: Request) -> dict:
    """Validate a canonical candle CSV upload without persisting or trading."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"text/csv", "text/plain", "application/csv"}:
        raise HTTPException(status_code=415, detail="Send the CSV body with Content-Type: text/csv")

    try:
        csv_content = (await request.body()).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded") from exc

    return parse_candle_csv(csv_content, _allowed_instrument_ids()).model_dump(mode="json")


@app.post("/api/v1/market-data/import")
async def import_market_data_csv(request: Request) -> dict:
    """Validate and persist a complete CSV file as one database transaction."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"text/csv", "text/plain", "application/csv"}:
        raise HTTPException(status_code=415, detail="Send the CSV body with Content-Type: text/csv")

    try:
        csv_content = (await request.body()).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded") from exc

    enabled_underlyings = get_enabled_underlyings()
    report = parse_candle_csv(csv_content, _allowed_instrument_ids())
    if report.errors:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Import rejected; fix all CSV validation errors and retry",
                "validation": report.model_dump(mode="json"),
            },
        )
    if not report.candles:
        raise HTTPException(status_code=422, detail="CSV contains no candle rows")

    try:
        result = await run_in_threadpool(
            PostgresCandleRepository().save_candles,
            report.candles,
            enabled_underlyings,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Market-data database operation failed; transaction rolled back") from exc

    return {
        "status": "IMPORTED",
        "total_rows": report.total_rows,
        "accepted_rows": report.accepted_rows,
        "inserted_rows": result["inserted_rows"],
        "skipped_existing_rows": result["skipped_existing_rows"],
        "warnings": [warning.model_dump(mode="json") for warning in report.warnings],
    }


@app.post("/api/v1/nse/fo-contract-masters/import")
async def stage_nse_fo_contract_master(request: Request) -> dict:
    """Stage the official compressed NSE F&O contract master without activating it."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"application/gzip", "application/x-gzip", "application/octet-stream"}:
        raise HTTPException(status_code=415, detail="Send the original GZIP file with Content-Type: application/gzip")
    payload = await request.body()
    try:
        content = decompress_nse_contract_master(payload).decode("utf-8-sig")
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    report = parse_nse_fo_contract_master(content)
    if report.errors or report.rejected_rows:
        raise HTTPException(status_code=422, detail={
            "message": "NSE contract master rejected; no rows were staged",
            "total_rows": report.total_rows,
            "rejected_rows": report.rejected_rows,
            "errors": [item.model_dump(mode="json") for item in report.errors[:100]],
        })
    if not report.raw_records:
        raise HTTPException(status_code=422, detail="NSE contract master contains no records")
    imported_by = request.headers.get("x-imported-by", "").strip()
    if not imported_by:
        raise HTTPException(status_code=400, detail="X-Imported-By header is required")
    source_name = request.headers.get("x-source-file-name", "NSE_FO_contract_master.csv.gz")[:255]
    try:
        result = await run_in_threadpool(
            NseFoContractMasterRepository().save_import,
            source_file_name=source_name,
            imported_by=imported_by[:100],
            report=report,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="NSE contract staging failed; transaction rolled back") from exc
    return {
        "status": result["status"],
        "import_id": str(result["import_id"]),
        "duplicate_source": result["duplicate_source"],
        "source_sha256": report.source_sha256,
        "total_rows": report.total_rows,
        "staged_rows": result.get("staged_rows", result["total_rows"]),
        "supported_rows": report.supported_rows,
        "unsupported_underlying_rows": report.unsupported_underlying_rows,
        "rejected_rows": report.rejected_rows,
        "canonical_contracts_created": 0,
        "provider_mappings_created": 0,
        "tick_size_verified": False,
    }



@app.post("/api/v1/nse/fo-bhavcopies/import")
async def import_nse_fo_bhavcopy(request: Request) -> dict:
    """Import one official NSE EOD BhavCopy ZIP as auditable raw daily data."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"application/zip", "application/x-zip-compressed", "application/octet-stream"}:
        raise HTTPException(status_code=415, detail="Send the original ZIP file with Content-Type: application/zip")
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_COMPRESSED_BYTES:
        raise HTTPException(status_code=413, detail="BhavCopy ZIP exceeds the 16 MiB compressed limit")
    chunks = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_COMPRESSED_BYTES:
            raise HTTPException(status_code=413, detail="BhavCopy ZIP exceeds the 16 MiB compressed limit")
        chunks.append(chunk)
    payload = b"".join(chunks)
    try:
        report = parse_nse_bhavcopy_zip(payload)
    except BhavCopyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    imported_by = request.headers.get("x-imported-by", "").strip()
    if not imported_by:
        raise HTTPException(status_code=400, detail="X-Imported-By header is required")
    source_name = request.headers.get("x-source-file-name", "NSE_FO_BhavCopy.zip")[:255]
    try:
        result = await run_in_threadpool(
            NseBhavCopyRepository().save_import,
            source_file_name=source_name, imported_by=imported_by[:100], report=report,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="NSE BhavCopy import failed; transaction rolled back") from exc
    return {
        "status": "DUPLICATE_SOURCE" if result["duplicate_source"] else "IMPORTED",
        "import_id": str(result["import_id"]),
        "trading_date": result["trading_date"].isoformat(),
        "total_rows": result["total_rows"],
        "inserted_rows": result["inserted_rows"],
        "duplicate_source": result["duplicate_source"],
        "same_day_contract_master_found": result.get("same_day_contract_master_found", False),
        "same_day_master_matched_rows": result.get("same_day_master_matched_rows", 0),
        "data_semantics": "RAW_EOD_ONLY; no intraday candles, canonical instruments, provider mappings, or orders created",
    }


@app.post("/api/v1/contracts/import/validate")
async def validate_contract_master(request: Request) -> dict:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"text/csv", "text/plain", "application/csv"}:
        raise HTTPException(status_code=415, detail="Send the CSV body with Content-Type: text/csv")
    try:
        content = (await request.body()).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded") from exc
    return parse_contract_master_csv(content).model_dump(mode="json")


@app.post("/api/v1/contracts/import")
async def import_contract_master(request: Request) -> dict:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"text/csv", "text/plain", "application/csv"}:
        raise HTTPException(status_code=415, detail="Send the CSV body with Content-Type: text/csv")
    try:
        content = (await request.body()).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded") from exc
    report = parse_contract_master_csv(content)
    if report.errors:
        raise HTTPException(status_code=422, detail={
            "message": "Contract master rejected; fix all validation errors and retry",
            "validation": report.model_dump(mode="json"),
        })
    if not report.contracts:
        raise HTTPException(status_code=422, detail="Contract master contains no contract rows")
    try:
        count = await run_in_threadpool(PostgresCandleRepository().save_contracts, report.contracts)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Contract master database operation failed; transaction rolled back") from exc
    return {"status": "IMPORTED", "accepted_rows": report.accepted_rows, "upserted_contracts": count}


@app.post("/api/v1/contracts/maintenance/deactivate-expired")
def deactivate_expired_contracts(request: Request) -> dict:
    """Deactivate expired NIFTY/BANKNIFTY derivatives without deleting history.

    This maintenance action is deny-by-default and uses the India-local date.
    It does not cancel positions or submit orders; paper/live position handling
    remains a separate risk-management workflow.
    """
    expected_token = os.getenv("CONTRACT_LIFECYCLE_TOKEN", "")
    supplied_token = request.headers.get("x-lifecycle-token", "")
    if not expected_token:
        raise HTTPException(status_code=503, detail="Contract lifecycle maintenance is not configured")
    if not supplied_token or not hmac.compare_digest(expected_token, supplied_token):
        raise HTTPException(status_code=403, detail="Contract lifecycle authentication failed")
    as_of_date = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    try:
        enabled = {item.symbol for item in get_enabled_underlyings()}
        result = PostgresCandleRepository().deactivate_expired_contracts(
            as_of_date=as_of_date,
            enabled_underlyings=enabled,
        )
        reviews = PaperTradingRepository().flag_expired_open_positions(
            as_of_date=as_of_date,
            enabled_underlyings=enabled,
        )
        return {
            "status": "COMPLETED",
            "contracts": result,
            "paper_position_expiry_reviews": reviews,
            "historical_data_retained": True,
            "positions_auto_settled": False,
        }
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Contract lifecycle maintenance failed; transaction rolled back") from exc


@app.post("/api/v1/provider-instrument-masters/import")
async def stage_provider_instrument_master(request: Request) -> dict:
    """Stage a fully validated provider master as unverified review evidence.

    Metadata headers are audit labels, not proof of source authenticity.
    This endpoint never activates or verifies provider instrument mappings.
    """
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"text/csv", "text/plain", "application/csv"}:
        raise HTTPException(status_code=415, detail="Send the CSV body with Content-Type: text/csv")
    provider_id = request.headers.get("x-provider-id", "").strip().upper()
    source_label = request.headers.get("x-source-label", "").strip()
    imported_by = request.headers.get("x-imported-by", "").strip()
    source_uri = request.headers.get("x-source-uri")
    if not provider_id or not source_label or not imported_by:
        raise HTTPException(
            status_code=422,
            detail="X-Provider-Id, X-Source-Label and X-Imported-By headers are required",
        )
    if len(provider_id) > 40 or len(source_label) > 200 or len(imported_by) > 120:
        raise HTTPException(status_code=422, detail="Provider/source/importer metadata exceeds allowed length")
    if source_uri and len(source_uri) > 2000:
        raise HTTPException(status_code=422, detail="X-Source-Uri exceeds 2000 characters")
    raw = await request.body()
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Provider instrument master exceeds 20 MiB")
    try:
        csv_content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded") from exc
    report = parse_provider_instrument_master(csv_content)
    if report.errors or report.rejected_rows:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Provider instrument master rejected; correct all validation errors before staging",
                "validation": report.model_dump(mode="json"),
            },
        )
    if not report.records:
        raise HTTPException(status_code=422, detail="Provider instrument master contains no instrument rows")
    try:
        result = await run_in_threadpool(
            ProviderInstrumentMasterRepository().save_import,
            provider_id=provider_id,
            source_label=source_label,
            source_uri=source_uri,
            imported_by=imported_by,
            report=report,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Provider master staging failed; transaction rolled back") from exc
    result["status"] = "PENDING_REVIEW"
    result["trust_status"] = "UNVERIFIED_SOURCE"
    result["verification_performed"] = False
    return result


@app.post("/api/v1/provider-instrument-masters/dhan/refresh")
async def refresh_dhan_instrument_master(request: Request) -> dict:
    """Fetch Dhan's official public master and stage it as unverified evidence.

    This downloads instrument reference data only; it does not require or use
    a market-data API token and never verifies mappings or opens a feed.
    """
    imported_by = request.headers.get("x-imported-by", "").strip()
    if not imported_by or len(imported_by) > 120:
        raise HTTPException(status_code=422, detail="X-Imported-By header is required (max 120 characters)")
    try:
        csv_content, source_uri, source_sha256 = await run_in_threadpool(fetch_dhan_instrument_master)
    except DhanInstrumentMasterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    report = parse_provider_instrument_master(csv_content)
    if report.errors or report.rejected_rows or not report.records:
        raise HTTPException(
            status_code=502,
            detail={
                "message": "Downloaded Dhan master failed normalized validation",
                "validation": report.model_dump(mode="json"),
            },
        )
    report.source_sha256 = source_sha256
    try:
        result = await run_in_threadpool(
            ProviderInstrumentMasterRepository().save_import,
            provider_id="DHAN",
            source_label="Dhan official compact instrument master",
            source_uri=source_uri,
            imported_by=imported_by,
            report=report,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Dhan master staging failed; transaction rolled back") from exc
    result["status"] = "UNCHANGED" if result.get("duplicate_source") else "PENDING_REVIEW"
    result["staged_new_import"] = not result.get("duplicate_source", False)
    result["trust_status"] = "UNVERIFIED_SOURCE"
    result["source_transport"] = "HTTPS_OFFICIAL_HOST"
    result["source_signature_verified"] = False
    result["verification_performed"] = False
    return result


@app.get("/api/v1/provider-instrument-masters")
def list_provider_instrument_master_imports(
    provider_id: str = Query(default="DHAN", min_length=1, max_length=40),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    """List recent staged provider master imports without exposing credentials."""
    try:
        imports = ProviderInstrumentMasterRepository().list_imports(provider_id, limit)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=422 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Provider master import listing failed") from exc
    return {"count": len(imports), "imports": imports}


@app.get("/api/v1/provider-instrument-masters/{import_id}/index-candidates")
def list_provider_index_mapping_candidates(import_id: str) -> dict:
    """List only Dhan index rows that match an enabled canonical index alias."""
    from uuid import UUID
    try:
        parsed_id = UUID(import_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="import_id must be a UUID") from exc
    try:
        result = ProviderInstrumentMasterRepository().list_index_candidates(
            parsed_id, {item.symbol for item in get_enabled_underlyings()}
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Index candidate lookup failed") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Provider instrument-master import not found")
    return result


@app.get("/api/v1/provider-instrument-masters/{import_id}")
def get_provider_instrument_master_import(import_id: str) -> dict:
    from uuid import UUID
    try:
        parsed_id = UUID(import_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="import_id must be a UUID") from exc
    try:
        result = ProviderInstrumentMasterRepository().get_import(parsed_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Provider master lookup failed") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Provider instrument-master import not found")
    result["trust_status"] = "UNVERIFIED_SOURCE"
    result["verification_performed"] = False
    return result



@app.post("/api/v1/provider-instrument-masters/{import_id}/verify")
def verify_provider_instrument_master_rows(
    import_id: str,
    review: ProviderInstrumentReviewRequest,
    request: Request,
) -> dict:
    """Approve selected exact contract matches behind a deny-by-default operator token."""
    from uuid import UUID
    try:
        parsed_id = UUID(import_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="import_id must be a UUID") from exc
    expected_token = os.getenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "")
    supplied_token = request.headers.get("x-review-token", "")
    if not expected_token or not supplied_token or not hmac.compare_digest(expected_token, supplied_token):
        raise HTTPException(status_code=503 if not expected_token else 403,
                            detail="Instrument-master review is not configured or reviewer authentication failed")
    reviewed_by = request.headers.get("x-reviewed-by", "").strip()
    if not reviewed_by or len(reviewed_by) > 120:
        raise HTTPException(status_code=422, detail="X-Reviewed-By header is required (max 120 characters)")
    try:
        return ProviderInstrumentMasterRepository().verify_reconciled_rows(
            import_id=parsed_id,
            row_numbers=review.row_numbers,
            reviewed_by=reviewed_by,
            rationale=review.rationale,
            acknowledge_unsigned_source=review.acknowledge_unsigned_source,
            enabled_underlyings={item.symbol for item in get_enabled_underlyings()},
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=409, detail="Verification transaction failed; no mappings were activated") from exc



@app.post("/api/v1/provider-instrument-masters/{import_id}/verify-index-mappings")
def verify_provider_index_mappings(
    import_id: str,
    review: ProviderIndexMappingReviewRequest,
    request: Request,
) -> dict:
    """Approve Dhan index tokens against enabled canonical index identities."""
    from uuid import UUID
    try:
        parsed_id = UUID(import_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="import_id must be a UUID") from exc
    expected_token = os.getenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "")
    supplied_token = request.headers.get("x-review-token", "")
    if not expected_token or not supplied_token or not hmac.compare_digest(expected_token, supplied_token):
        raise HTTPException(status_code=503 if not expected_token else 403,
                            detail="Instrument-master review is not configured or reviewer authentication failed")
    reviewed_by = request.headers.get("x-reviewed-by", "").strip()
    if not reviewed_by or len(reviewed_by) > 120:
        raise HTTPException(status_code=422, detail="X-Reviewed-By header is required (max 120 characters)")
    try:
        result = ProviderInstrumentMasterRepository().verify_index_mappings(
            import_id=parsed_id,
            selections=[item.model_dump() for item in review.selections],
            reviewed_by=reviewed_by,
            rationale=review.rationale,
            acknowledge_unsigned_source=review.acknowledge_unsigned_source,
            enabled_underlyings={item.symbol for item in get_enabled_underlyings()},
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=409, detail="Index mapping verification failed; no mappings were activated") from exc

    # The explicit operator approval is also the point at which the feed may
    # safely retry startup against the newly verified index mappings.
    runner = getattr(app.state, "dhan_feed_runner", None)
    if runner is None:
        result["feed_status"] = "AUTO_START_DISABLED_OR_NOT_CONFIGURED"
        return result
    try:
        current_status = runner.status().get("status", "UNKNOWN")
        if current_status not in {"CONNECTED", "CONNECTING"}:
            feed_started = runner.start()
            result["feed_start_requested"] = bool(feed_started)
            if feed_started and getattr(app.state, "dhan_candle_worker", None) is None:
                candle_worker = DhanCandleIngestionWorker(runner)
                candle_worker.start()
                app.state.dhan_candle_worker = candle_worker
            quote_auto_start = os.getenv(
                "DHAN_PAPER_QUOTE_EXECUTION_AUTO_START", "false"
            ).strip().lower() in {"1", "true", "yes", "on"}
            if feed_started and quote_auto_start and getattr(app.state, "dhan_paper_quote_worker", None) is None:
                try:
                    quote_worker = DhanPaperQuoteWorker(runner)
                    quote_worker.start()
                    app.state.dhan_paper_quote_worker = quote_worker
                except Exception as exc:
                    app.state.dhan_paper_quote_worker_start_error = type(exc).__name__
        result["feed_status"] = runner.status().get("status", "UNKNOWN")
    except Exception as exc:
        result["feed_start_error"] = type(exc).__name__
        result["feed_status"] = runner.status().get("status", "STARTUP_ERROR")
    return result


@app.post("/api/v1/provider-instrument-masters/mappings/revoke")
def revoke_provider_instrument_mapping(
    review: ProviderInstrumentRevocationRequest,
    request: Request,
) -> dict:
    """Revoke an active verified mapping through the audited operator-review gate."""
    expected_token = os.getenv("INSTRUMENT_MASTER_REVIEW_TOKEN", "")
    supplied_token = request.headers.get("x-review-token", "")
    if not expected_token or not supplied_token or not hmac.compare_digest(expected_token, supplied_token):
        raise HTTPException(status_code=503 if not expected_token else 403,
                            detail="Instrument-master review is not configured or reviewer authentication failed")
    reviewed_by = request.headers.get("x-reviewed-by", "").strip()
    if not reviewed_by or len(reviewed_by) > 120:
        raise HTTPException(status_code=422, detail="X-Reviewed-By header is required (max 120 characters)")
    try:
        return ProviderInstrumentMasterRepository().revoke_mapping(
            provider_id=review.provider_id.strip().upper(),
            instrument_id=review.instrument_id.strip(),
            reviewed_by=reviewed_by,
            rationale=review.rationale,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=409, detail="Revocation transaction failed; mapping state was not changed") from exc


@app.get("/api/v1/provider-instrument-masters/{import_id}/reconciliation")
def preview_provider_instrument_master_reconciliation(import_id: str) -> dict:
    """Preview exact canonical matches; this endpoint never verifies or activates mappings."""
    from uuid import UUID
    try:
        parsed_id = UUID(import_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="import_id must be a UUID") from exc
    try:
        result = ProviderInstrumentMasterRepository().preview_reconciliation(
            parsed_id, {item.symbol for item in get_enabled_underlyings()}
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Provider master reconciliation query failed") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Provider instrument-master import not found")
    return result


@app.post("/api/v1/contracts/select-option")
def select_option_contract(request: OptionContractSelectionRequest) -> dict:
    """Select nearest-expiry ATM/ITM/OTM option using canonical contract metadata."""
    underlying = request.underlying.strip().upper()
    enabled = {item.symbol for item in get_enabled_underlyings()}
    if underlying not in enabled:
        raise HTTPException(status_code=404, detail="Unknown or disabled underlying")
    try:
        selected = PostgresCandleRepository().select_option_contract(
            underlying=underlying,
            option_type=request.option_type.value,
            spot_price=request.spot_price,
            expiry_date=request.expiry_date,
            moneyness=request.moneyness,
            max_distance_pct=request.max_distance_pct,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Option contract selection query failed") from exc
    if selected is None:
        raise HTTPException(
            status_code=404,
            detail="No active option contract matched the requested expiry, moneyness and distance limit",
        )
    return selected


@app.get("/api/v1/contracts")
def list_derivative_contracts(
    underlying: str | None = None,
    expiry: str | None = None,
    instrument_type: str | None = Query(default=None, pattern="^(FUTURE|OPTION)$"),
    option_type: str | None = Query(default=None, pattern="^(CE|PE)$"),
    strike_price: Decimal | None = Query(default=None, gt=0),
) -> dict:
    enabled = {item.symbol for item in get_enabled_underlyings()}
    if underlying and underlying not in enabled:
        raise HTTPException(status_code=404, detail="Unknown or disabled underlying")
    if option_type and instrument_type == "FUTURE":
        raise HTTPException(status_code=422, detail="option_type cannot be used with FUTURE")
    try:
        repository = PostgresCandleRepository()
        requested_underlyings = [underlying] if underlying else sorted(enabled)
        contracts = []
        for symbol in requested_underlyings:
            contracts.extend(repository.list_contracts(
                underlying=symbol, expiry=expiry,
                instrument_type=instrument_type, option_type=option_type,
                strike_price=strike_price,
            ))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Contract lookup database query failed") from exc
    return {"count": len(contracts), "contracts": contracts}


@app.get("/api/v1/market-data/candles")
def get_market_data_candles(
    instrument_id: str,
    interval: CandleInterval,
    start: datetime,
    end: datetime,
    limit: int = Query(default=50000, ge=1, le=50000),
) -> dict:
    """Read candles in [start, end), sorted oldest first."""
    if instrument_id not in _registered_instrument_ids():
        raise HTTPException(status_code=404, detail="Unknown instrument_id")
    if start.tzinfo is None or start.utcoffset() is None or end.tzinfo is None or end.utcoffset() is None:
        raise HTTPException(status_code=422, detail="start and end must include timezone offsets")
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be earlier than end")

    try:
        candles = PostgresCandleRepository().get_candles(
            instrument_id=instrument_id,
            interval=interval.value,
            start=start,
            end=end,
            limit=limit,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Market-data database query failed") from exc

    return {
        "instrument_id": instrument_id,
        "interval": interval.value,
        "count": len(candles),
        "candles": [candle.model_dump(mode="json") for candle in candles],
    }


@app.get("/api/v1/market-data/live-candles")
def get_live_market_data_candles(
    instrument_id: str,
    interval: CandleInterval,
    start: datetime,
    end: datetime,
    limit: int = Query(default=50000, ge=1, le=50000),
) -> dict:
    """Return persisted and forming Dhan tick-aggregated candles for a chart range."""
    if instrument_id not in _registered_instrument_ids():
        raise HTTPException(status_code=404, detail="Unknown instrument_id")
    if start.tzinfo is None or start.utcoffset() is None or end.tzinfo is None or end.utcoffset() is None:
        raise HTTPException(status_code=422, detail="start and end must include timezone offsets")
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be earlier than end")

    try:
        stored = PostgresCandleRepository().get_candles(
            instrument_id=instrument_id, interval=interval.value,
            start=start, end=end, limit=limit,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Live candle database query failed") from exc

    # This endpoint is specifically for the live Dhan tick-aggregation path.
    # Historical Dhan API candles remain the source for the rest of the chart.
    live = [candle for candle in stored if candle.source.value == "BROKER"]
    worker = getattr(app.state, "dhan_candle_worker", None)
    forming = worker.live_candles(
        interval=interval.value, instrument_id=instrument_id
    ) if worker is not None else []
    live_by_timestamp = {candle.timestamp: candle for candle in live}
    for candle in forming:
        if start.astimezone(timezone.utc) <= candle.timestamp < end.astimezone(timezone.utc):
            live_by_timestamp[candle.timestamp] = candle
    candles = [live_by_timestamp[key] for key in sorted(live_by_timestamp)]
    live_underlying = next((
        item for item in get_live_feed_underlyings()
        if f"{item.exchange}:{item.symbol}:INDEX" == instrument_id
    ), None)
    market_data_mode = getattr(live_underlying, "market_data_mode", "LTP")
    volume_available = market_data_mode in {"QUOTE", "FULL"}
    return {
        "instrument_id": instrument_id,
        "interval": interval.value,
        "count": len(candles),
        "candles": [candle.model_dump(mode="json") for candle in candles],
        "forming": any(candle.timestamp in {item.timestamp for item in forming} for candle in candles),
        "volume_available": volume_available,
        "worker_status": worker.status().get("status") if worker is not None else "NOT_RUNNING",
    }


@app.get("/api/v1/market-data/history")
async def get_dhan_index_history(
    instrument_id: str,
    interval: CandleInterval,
    start: datetime,
    end: datetime,
) -> dict:
    """Fetch genuine Dhan index history in bounded, rate-safe date batches."""
    enabled_ids = {f"{item.exchange}:{item.symbol}:INDEX" for item in get_enabled_underlyings()}
    if instrument_id not in enabled_ids:
        raise HTTPException(status_code=404, detail="Unknown or disabled index instrument")
    if start.tzinfo is None or start.utcoffset() is None or end.tzinfo is None or end.utcoffset() is None:
        raise HTTPException(status_code=422, detail="start and end must include timezone offsets")
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be earlier than end")

    settings = DhanSettings.from_env()
    if not settings.data_api_subscribed or not settings.access_token:
        raise HTTPException(status_code=503, detail="Dhan Data API subscription and access token are required for historical charts")
    try:
        mappings = await run_in_threadpool(ProviderInstrumentMappingRepository().list_for_instrument, instrument_id)
    except (RuntimeError, psycopg.Error) as exc:
        raise HTTPException(status_code=503, detail="Verified Dhan index mapping lookup failed") from exc
    mapping = next((item for item in mappings if item["provider_id"] == "DHAN"
        and item["exchange_segment"] == "IDX_I" and item["is_active"] is True
        and item["verified_at"] is not None and str(item["provider_security_id"]).isdigit()), None)
    if mapping is None:
        raise HTTPException(status_code=409, detail="No active, operator-verified Dhan index mapping is available")

    ist = ZoneInfo("Asia/Kolkata")
    requested_start = start.astimezone(ist)
    requested_end = end.astimezone(ist)
    is_intraday = interval not in {CandleInterval.ONE_DAY, CandleInterval.ONE_WEEK, CandleInterval.ONE_MONTH}
    source_interval = {
        CandleInterval.ONE_MINUTE: "1",
        CandleInterval.THREE_MINUTES: "1",
        CandleInterval.FIVE_MINUTES: "5",
        CandleInterval.FIFTEEN_MINUTES: "15",
        CandleInterval.TWENTY_FIVE_MINUTES: "25",
        CandleInterval.THIRTY_MINUTES: "5",
        CandleInterval.ONE_HOUR: "60",
    }.get(interval)
    if not is_intraday and requested_end.date() < NIFTY_HISTORY_START:
        raise HTTPException(status_code=422, detail={
            "message": "The requested date range is before the published NIFTY 50 historical series start.",
            "available_from": NIFTY_HISTORY_START.isoformat(),
            "requested_interval": interval.value,
        })
    if is_intraday:
        today_ist = datetime.now(ist).date()
        try:
            earliest = today_ist.replace(year=today_ist.year - INTRADAY_HISTORY_YEARS)
        except ValueError:
            earliest = today_ist.replace(year=today_ist.year - INTRADAY_HISTORY_YEARS, day=28)
        if requested_start.date() < earliest:
            raise HTTPException(status_code=422, detail={
                "message": "Requested intraday history starts before Dhan's documented active-instrument retention window.",
                "available_from": earliest.isoformat(), "available_to": datetime.now(ist).date().isoformat(),
                "requested_interval": interval.value, "source_interval": source_interval,
            })
        request_dates = split_date_range(requested_start.date(), requested_end.date(), max_days=INTRADAY_REQUEST_WINDOW_DAYS)
        endpoint = f"{DHAN_CHARTS_URL}/intraday"
    else:
        request_dates = split_date_range(max(requested_start.date(), NIFTY_HISTORY_START), requested_end.date(), max_days=DAILY_REQUEST_WINDOW_DAYS)
        endpoint = f"{DHAN_CHARTS_URL}/historical"
        source_interval = "1d"

    successful_provider_windows = 0
    first_no_data_error: httpx.HTTPStatusError | None = None

    async def fetch_window(client: httpx.AsyncClient, first: date, last: date) -> list[dict]:
        if is_intraday:
            window_start = max(requested_start, datetime.combine(first, time(9, 15), tzinfo=ist))
            window_end = min(requested_end, datetime.combine(last, time(15, 30), tzinfo=ist))
            if window_start >= window_end:
                return []
            payload = {
                "securityId": str(mapping["provider_security_id"]), "exchangeSegment": "IDX_I",
                "instrument": "INDEX", "interval": int(source_interval), "oi": False,
                "fromDate": window_start.strftime("%Y-%m-%d %H:%M:%S"),
                "toDate": window_end.strftime("%Y-%m-%d %H:%M:%S"),
            }
        else:
            payload = {
                "securityId": str(mapping["provider_security_id"]), "exchangeSegment": "IDX_I",
                "instrument": "INDEX", "expiryCode": 0, "oi": False,
                "fromDate": first.isoformat(), "toDate": (last + timedelta(days=1)).isoformat(),
            }
        response = None
        for attempt in range(4):
            response = await client.post(endpoint, headers={"access-token": settings.access_token, "Content-Type": "application/json"}, json=payload)
            if response.status_code not in {429, 500, 502, 503, 504} or attempt == 3:
                break
            retry_after = response.headers.get("Retry-After")
            delay = min(8.0, float(retry_after)) if retry_after and retry_after.replace(".", "", 1).isdigit() else 0.5 * (2 ** attempt)
            await asyncio.sleep(delay)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Dhan returns DH-907 when a daily request window contains no
            # trading session (for example, a trailing weekend/market holiday).
            # Split that window down to individual dates so valid earlier
            # candles are not discarded with an empty trailing window.
            nonlocal first_no_data_error
            provider_code = None
            try:
                error_body = response.json()
                remarks = error_body.get("remarks") if isinstance(error_body, dict) else None
                data = error_body.get("data") if isinstance(error_body, dict) else None
                for candidate in (remarks, data, error_body):
                    if isinstance(candidate, dict):
                        provider_code = candidate.get("error_code") or candidate.get("errorCode") or candidate.get("code")
                        if provider_code:
                            break
            except (ValueError, TypeError):
                pass
            if not is_intraday and str(provider_code) == "DH-907":
                if first_no_data_error is None:
                    first_no_data_error = exc
                if first < last:
                    midpoint = first + timedelta(days=(last - first).days // 2)
                    left = await fetch_window(client, first, midpoint)
                    right = await fetch_window(client, midpoint + timedelta(days=1), last)
                    return left + right
                return []
            raise
        nonlocal successful_provider_windows
        successful_provider_windows += 1
        body = response.json()
        if not isinstance(body, dict) or str(body.get("status", "success")).lower() not in {"success", "true", "200"}:
            raise ValueError("Dhan historical API returned an unsuccessful status")
        return normalize_chart_payload(body, instrument_id=instrument_id, interval=source_interval)

    try:
        semaphore = asyncio.Semaphore(5)
        rate_lock = asyncio.Lock()
        last_request_at = 0.0
        async with httpx.AsyncClient(timeout=45.0) as client:
            async def bounded_fetch(first: date, last: date):
                nonlocal last_request_at
                async with semaphore:
                    async with rate_lock:
                        loop = asyncio.get_running_loop()
                        delay = 0.21 - (loop.time() - last_request_at)
                        if delay > 0:
                            await asyncio.sleep(delay)
                        last_request_at = loop.time()
                    return await fetch_window(client, first, last)
            batches = await asyncio.gather(*(bounded_fetch(first, last) for first, last in request_dates))
        if not is_intraday and successful_provider_windows == 0 and first_no_data_error is not None:
            # Every attempted daily window was rejected: preserve Dhan's real
            # provider error instead of disguising an invalid request as empty history.
            raise first_no_data_error
        rows_by_timestamp = {row["timestamp"]: row for batch in batches for row in batch}
        rows = sorted(rows_by_timestamp.values(), key=lambda row: row["timestamp"])
        if interval in {CandleInterval.THREE_MINUTES, CandleInterval.THIRTY_MINUTES, CandleInterval.ONE_WEEK, CandleInterval.ONE_MONTH}:
            rows = aggregate_candles(rows, interval=interval.value)
        start_utc, end_utc = start.astimezone(ZoneInfo("UTC")), end.astimezone(ZoneInfo("UTC"))
        rows = [row for row in rows if start_utc <= datetime.fromisoformat(row["timestamp"]) < end_utc]
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in {400, 422}:
            # Preserve Dhan's own validation response. The previous generic
            # message hid whether the provider rejected a field, date window,
            # instrument mapping, or account entitlement.
            try:
                provider_body = exc.response.json()
                provider_detail = provider_body.get("remarks") or provider_body.get("data") or provider_body
                provider_message = str(
                    provider_detail.get("errorMessage")
                    or provider_detail.get("error_message")
                    or provider_detail.get("message")
                    or provider_detail
                )[:500] if isinstance(provider_detail, dict) else str(provider_detail)[:500]
                provider_code = (
                    provider_detail.get("errorCode")
                    or provider_detail.get("error_code")
                    or provider_detail.get("code")
                ) if isinstance(provider_detail, dict) else None
            except (ValueError, TypeError):
                provider_message = exc.response.text[:500]
                provider_code = None
            raise HTTPException(status_code=422, detail={
                "message": "Dhan rejected this historical date range or interval. No alternate interval was substituted.",
                "provider_status": status, "provider_code": provider_code,
                "provider_message": provider_message,
                "requested_interval": interval.value,
                "source_interval": source_interval,
                "requested_from": requested_start.isoformat(),
                "requested_to": requested_end.isoformat(),
                "hint": "The provider response above identifies the rejected input; no sample or substitute candles were returned.",
            }) from exc
        raise HTTPException(status_code=502, detail=f"Dhan historical data request failed: HTTP {status}") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Dhan historical data request failed: {type(exc).__name__}") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="Dhan historical data response could not be validated") from exc

    return {
        "provider_id": "DHAN", "instrument_id": instrument_id, "interval": interval.value,
        "count": len(rows), "candles": rows, "source": "DHAN_HISTORICAL_API",
        "source_interval": source_interval, "request_batches": len(request_dates),
        "available_history_start": rows[0]["timestamp"] if rows else None,
        "available_history_end": rows[-1]["timestamp"] if rows else None,
        "requested_history_start": requested_start.isoformat(),
        "requested_history_end": requested_end.isoformat(),
        "documented_retention_start": (datetime.now(ist).date().replace(year=datetime.now(ist).date().year - INTRADAY_HISTORY_YEARS)).isoformat() if is_intraday else NIFTY_HISTORY_START.isoformat(),
        "timezone": "Asia/Kolkata", "read_only": True,
    }


@app.post("/api/v1/risk/position-size")
def calculate_fno_position_size(request: PositionSizingRequest) -> dict:
    """Calculate a conservative whole-lot size; this endpoint never places orders."""
    try:
        return calculate_position_size(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/paper/accounts")
def create_paper_account(request: PaperAccountCreate) -> dict:
    """Create an isolated paper account; no broker credentials or live funds are used."""
    try:
        return PaperTradingRepository().create_account(request)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper account database operation failed") from exc


@app.post("/api/v1/paper/orders/preview")
def preview_paper_entry(request: PaperRiskPreviewRequest) -> dict:
    """Read-only paper entry risk and cash preflight; never creates an order."""
    try:
        return PaperTradingRepository().preview_entry(request, get_enabled_underlyings())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper risk preview database query failed") from exc


@app.post("/api/v1/paper/orders/entry")
def submit_paper_entry(request: PaperEntryOrderRequest) -> dict:
    """Queue a simulated long-option entry; optionally require an exact eligible candle timestamp."""
    try:
        return PaperTradingRepository().submit_entry(request, get_enabled_underlyings())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper order database operation failed") from exc


@app.post("/api/v1/paper/orders/exit")
def submit_paper_exit(request: PaperExitOrderRequest) -> dict:
    """Queue a simulated position exit; optionally require an exact eligible candle timestamp."""
    try:
        return PaperTradingRepository().submit_exit(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper exit database operation failed") from exc


@app.post("/api/v1/paper/market-data/process")
def process_paper_candle(request: PaperCandleProcessRequest) -> dict:
    """Advance one paper account using one canonical market-data candle."""
    try:
        return PaperTradingRepository().process_candle(
            request.account_id, request.candle, get_enabled_underlyings()
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper candle processing failed; transaction rolled back") from exc



@app.post("/api/v1/paper/accounts/{account_id}/quote-execution")
def set_paper_quote_execution(account_id: str, request: PaperQuoteExecutionToggle) -> dict:
    """Explicitly enable or disable quote-driven fills for one paper account."""
    try:
        return PaperTradingRepository().set_quote_execution_enabled(account_id, request.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper quote-execution setting update failed") from exc


@app.post("/api/v1/paper/market-data/process-quote")
def process_paper_quote(request: PaperQuoteProcessRequest) -> dict:
    """Advance an explicitly opted-in paper account using one fresh full-depth quote."""
    try:
        return PaperTradingRepository().process_quote(
            request.account_id, request.tick, get_enabled_underlyings()
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper quote processing failed; transaction rolled back") from exc

@app.post("/api/v1/market-data/replay/paper")
def replay_market_data_into_paper_account(request: PaperMarketDataReplayRequest) -> dict:
    """Replay stored canonical candles through the paper-trading lifecycle.

    This is deterministic historical replay, not a live market-data connection.
    Each candle is processed in timestamp order and the paper repository's
    per-account watermark prevents duplicate or out-of-order processing.
    """
    if request.instrument_id not in _allowed_instrument_ids():
        raise HTTPException(status_code=404, detail="Unknown or disabled instrument_id")
    try:
        provider = _market_data_replay_provider()
        repository = PaperTradingRepository()
        processed = []
        for candle in provider.iter_candles(
            instrument_id=request.instrument_id,
            interval=request.interval,
            start=request.start,
            end=request.end,
            limit=request.limit,
        ):
            result = repository.process_candle(
                request.account_id, candle, get_enabled_underlyings()
            )
            processed.append({
                "timestamp": candle.timestamp,
                "instrument_id": candle.instrument_id,
                "result": result,
            })
        return {
            "status": "REPLAYED" if processed else "NO_DATA",
            "provider": provider.provider_id,
            "account_id": request.account_id,
            "instrument_id": request.instrument_id,
            "interval": request.interval.value,
            "processed_candles": len(processed),
            "results": processed,
            "execution_mode": "PAPER_ONLY",
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Market-data replay failed; the current candle transaction was rolled back") from exc


@app.get("/api/v1/paper/accounts")
def list_paper_accounts() -> dict:
    """List isolated paper accounts; this endpoint never exposes broker accounts."""
    try:
        rows = PaperTradingRepository().list_accounts()
        return {"count": len(rows), "accounts": rows}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper account list query failed") from exc


@app.get("/api/v1/paper/accounts/{account_id}")
def get_paper_account(account_id: str) -> dict:
    try:
        return PaperTradingRepository().account_summary(account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper account query failed") from exc


@app.get("/api/v1/paper/accounts/{account_id}/performance")
def get_paper_performance(account_id: str) -> dict:
    try:
        return PaperTradingRepository().performance_summary(account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper performance query failed") from exc


@app.get("/api/v1/paper/accounts/{account_id}/orders")
def get_paper_orders(account_id: str) -> dict:
    try:
        rows = PaperTradingRepository().list_orders(account_id)
        return {"count": len(rows), "orders": rows}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper order query failed") from exc


@app.get("/api/v1/paper/expiry-reviews")
def list_paper_position_expiry_reviews(
    account_id: str | None = None,
    open_only: bool = True,
) -> dict:
    """List paper positions requiring operator review after contract expiry."""
    try:
        reviews = PaperTradingRepository().list_expiry_reviews(
            account_id=account_id,
            open_only=open_only,
        )
        return {"count": len(reviews), "reviews": reviews}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper position expiry review lookup failed") from exc


@app.get("/api/v1/paper/accounts/{account_id}/positions")
def get_paper_positions(account_id: str, open_only: bool = True) -> dict:
    try:
        rows = PaperTradingRepository().list_positions(account_id, open_only)
        return {"count": len(rows), "positions": rows}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Paper position query failed") from exc


@app.post("/api/v1/backtests/run")
def run_backtest(request: BacktestRequest) -> dict:
    """Run a historical simulation over candles persisted in PostgreSQL."""
    # Contract-level sizing and derivative-specific backtest semantics are not
    # implemented yet; keep this first simulator restricted to index candles.
    if request.instrument_id not in _enabled_index_ids():
        raise HTTPException(status_code=404, detail="Backtesting currently supports enabled index instruments only")
    try:
        repository = PostgresCandleRepository()
        candles = repository.get_candles(
            instrument_id=request.instrument_id,
            interval=request.interval.value,
            start=request.start,
            end=request.end,
            limit=request.candle_limit,
        )
        if not candles:
            raise HTTPException(status_code=422, detail="No stored candles found for the requested range")
        return run_ema_crossover_backtest(candles, request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Backtest market-data query failed") from exc


@app.post("/api/v1/backtests/confluence/walk-forward")
def run_confluence_walk_forward_backtest(request: ConfluenceWalkForwardRequest) -> dict:
    """Select confluence parameters in training windows and evaluate on later windows."""
    try:
        return run_confluence_walk_forward(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/backtests/derivatives/confluence/run")
def run_confluence_option_backtest(request: ConfluenceDerivativeBacktestRequest) -> dict:
    """Run a lot-sized confluence backtest using registered option contract metadata."""
    enabled = {item.symbol for item in get_enabled_underlyings()}
    try:
        repository = PostgresCandleRepository()
        contract = repository.get_contract(request.contract_id)
        if contract is None:
            raise HTTPException(status_code=404, detail="Unknown registered derivative contract")
        if contract.underlying_symbol not in enabled:
            raise HTTPException(status_code=404, detail="Contract underlying is not enabled")
        return run_confluence_derivative_backtest(request, contract)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Confluence derivative backtest contract lookup failed") from exc


@app.post("/api/v1/backtests/confluence/run")
def run_confluence_strategy_backtest(request: ConfluenceBacktestRequest) -> dict:
    """Run cost-aware next-candle backtest for supplied confluence strategy candles."""
    try:
        return run_confluence_backtest(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/backtests/derivatives/run")
def run_derivative_backtest(request: DerivativeBacktestRequest) -> dict:
    """Run a lot-sized historical backtest for one registered long-option contract."""
    enabled = {item.symbol for item in get_enabled_underlyings()}
    try:
        repository = PostgresCandleRepository()
        contract = repository.get_contract(request.contract_id)
        if contract is None:
            raise HTTPException(status_code=404, detail="Unknown derivative contract")
        if contract.underlying_symbol not in enabled:
            raise HTTPException(status_code=404, detail="Contract underlying is not enabled")
        if contract.instrument_type.value != "OPTION":
            raise HTTPException(status_code=422, detail="Initial derivative backtesting supports OPTION contracts only")
        if contract.expiry_date is None:
            raise HTTPException(status_code=422, detail="Registered option contract is missing expiry_date")
        india = ZoneInfo("Asia/Kolkata")
        start_date = request.start.astimezone(india).date()
        end_date = request.end.astimezone(india).date()
        if start_date > contract.expiry_date or end_date > contract.expiry_date + timedelta(days=1):
            raise HTTPException(
                status_code=422,
                detail="Backtest range must not extend beyond the registered contract expiry day; expiry settlement is not simulated",
            )
        candles = repository.get_candles(
            instrument_id=request.contract_id,
            interval=request.interval.value,
            start=request.start,
            end=request.end,
            limit=request.candle_limit,
        )
        if not candles:
            raise HTTPException(status_code=422, detail="No stored contract candles found for the requested range")
        return run_long_option_backtest(candles, contract, request)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Derivative backtest market-data query failed") from exc


@app.post("/api/v1/strategies/ema-crossover/signals")
def generate_strategy_signals(request: StrategySignalRequest) -> dict:
    """Generate close-confirmed strategy signals without submitting orders."""
    try:
        return generate_ema_crossover_signals(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/strategies/confluence/signals")
def generate_confluence_strategy_signals(request: ConfluenceStrategyRequest) -> dict:
    """Generate close-confirmed EMA/RSI/VWAP/ATR confluence signals only."""
    try:
        return generate_confluence_signals(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/indicators/calculate")
def calculate_indicators(request: IndicatorCalculationRequest) -> dict:
    """Calculate EMA, RSI, session VWAP and ATR for supplied canonical candles."""
    try:
        rows = calculate_technical_indicators(
            candles=request.candles,
            ema_periods=request.ema_periods,
            rsi_period=request.rsi_period,
            atr_period=request.atr_period,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "instrument_id": request.instrument_id,
        "interval": request.interval.value,
        "count": len(rows),
        "candles": rows,
    }


@app.get("/api/v1/operations/database")
def database_inventory() -> dict:
    """Read-only database size and largest-table diagnostics; never deletes data."""
    try:
        return get_database_inventory()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
