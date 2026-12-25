"""Paper-only consumer for the independent Dhan full-depth quote stream."""
from datetime import datetime, timezone
from threading import Event, RLock, Thread

from app.contracts.market_tick import MarketTick
from app.storage.paper_trading import PaperTradingRepository
from app.universe import get_enabled_underlyings


class DhanPaperQuoteWorker:
    """Fan out fresh quote snapshots to accounts that explicitly opted in.

    This worker never calls a broker order API. Each account's repository
    transaction applies its own risk, cash, quote-watermark and fill checks.
    """

    def __init__(
        self,
        feed_runner,
        *,
        paper_repository: PaperTradingRepository | None = None,
        enabled_underlyings=None,
    ) -> None:
        self.feed_runner = feed_runner
        self.paper_repository = paper_repository or PaperTradingRepository()
        self.enabled_underlyings = list(
            enabled_underlyings if enabled_underlyings is not None else get_enabled_underlyings()
        )
        self._stop = Event()
        self._thread: Thread | None = None
        self._lock = RLock()
        self._status = "NOT_STARTED"
        self._seen_quotes = 0
        self._quotes_without_enabled_accounts = 0
        self._ignored_non_option_quotes = 0
        self._processed_account_quotes = 0
        self._filled_orders = 0
        self._waiting_orders = 0
        self._rejected_orders = 0
        self._skipped_account_quotes = 0
        self._failed_account_quotes = 0
        self._failed_account_lookups = 0
        self._last_quote_received_at: datetime | None = None
        self._last_error: str | None = None

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop.clear()
            self._status = "RUNNING"
            self._thread = Thread(target=self._run, name="dhan-paper-quote-worker", daemon=True)
            self._thread.start()
        return True

    def _process_tick(self, tick: MarketTick) -> None:
        with self._lock:
            self._seen_quotes += 1
            self._last_quote_received_at = tick.received_at
            self._last_error = None
        if tick.instrument_id.endswith(":INDEX"):
            with self._lock:
                self._ignored_non_option_quotes += 1
            return

        try:
            account_ids = self.paper_repository.list_quote_enabled_account_ids()
        except Exception as exc:
            with self._lock:
                self._failed_account_lookups += 1
                self._last_error = type(exc).__name__
            return

        if not account_ids:
            with self._lock:
                self._quotes_without_enabled_accounts += 1
            return

        for account_id in account_ids:
            try:
                result = self.paper_repository.process_quote(
                    account_id, tick, self.enabled_underlyings,
                    observed_at=datetime.now(timezone.utc),
                )
            except ValueError as exc:
                # Stale snapshots, quote watermarks and contract checks are
                # expected safety rejections, not worker crashes.
                with self._lock:
                    self._skipped_account_quotes += 1
                    self._last_error = str(exc)[:200]
                continue
            except Exception as exc:
                with self._lock:
                    self._failed_account_quotes += 1
                    self._last_error = type(exc).__name__
                continue

            with self._lock:
                self._processed_account_quotes += 1
                self._filled_orders += len(result.get("filled_order_ids", []))
                self._filled_orders += len(result.get("automatic_exit_order_ids", []))
                self._waiting_orders += len(result.get("waiting_orders", []))
                self._rejected_orders += len(result.get("rejected_orders", []))

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                tick = self.feed_runner.get_quote_tick(timeout=0.25)
                if tick is not None:
                    self._process_tick(tick)
        finally:
            with self._lock:
                self._status = "STOPPED"

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        with self._lock:
            thread = self._thread
            self._status = "STOPPING"
        if thread is not None and thread.is_alive():
            thread.join(timeout=max(0.0, timeout))
        with self._lock:
            if thread is not None and thread.is_alive():
                self._status = "STOPPING"
            else:
                self._status = "STOPPED"

    def status(self) -> dict:
        with self._lock:
            return {
                "status": self._status,
                "seen_quotes": self._seen_quotes,
                "quotes_without_enabled_accounts": self._quotes_without_enabled_accounts,
                "ignored_non_option_quotes": self._ignored_non_option_quotes,
                "processed_account_quotes": self._processed_account_quotes,
                "filled_orders": self._filled_orders,
                "waiting_orders": self._waiting_orders,
                "rejected_orders": self._rejected_orders,
                "skipped_account_quotes": self._skipped_account_quotes,
                "failed_account_quotes": self._failed_account_quotes,
                "failed_account_lookups": self._failed_account_lookups,
                "last_quote_received_at": self._last_quote_received_at,
                "last_error": self._last_error,
            }
