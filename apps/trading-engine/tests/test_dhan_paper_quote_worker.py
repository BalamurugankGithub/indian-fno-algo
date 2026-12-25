from datetime import datetime, timedelta, timezone

from app.contracts.market_tick import MarketTick
from app.ingestion.dhan_paper_quote_worker import DhanPaperQuoteWorker


NOW = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def quote():
    return MarketTick(
        instrument_id="NSE:NIFTY:2027-01-28:25000:CE",
        timestamp=NOW - timedelta(hours=1),
        received_at=NOW,
        last_price="100",
        bid_price="99.95",
        ask_price="100",
        bid_quantity=100,
        ask_quantity=100,
    )


class FakeFeedRunner:
    def get_quote_tick(self, timeout=None):
        return None


class FakePaperRepository:
    def __init__(self, accounts=None, *, error=None):
        self.accounts = accounts or []
        self.error = error
        self.calls = []

    def list_quote_enabled_account_ids(self):
        if self.error:
            raise self.error
        return self.accounts

    def process_quote(self, account_id, tick, enabled_underlyings, *, observed_at):
        if self.error:
            raise self.error
        self.calls.append((account_id, tick.instrument_id, observed_at))
        return {
            "filled_order_ids": ["entry-1"] if account_id == "paper-a" else [],
            "automatic_exit_order_ids": [],
            "waiting_orders": [{"reason": "INSUFFICIENT_DISPLAYED_LIQUIDITY"}],
            "rejected_orders": [],
        }


def test_worker_processes_quotes_only_for_explicitly_enabled_accounts():
    repository = FakePaperRepository(["paper-a", "paper-b"])
    worker = DhanPaperQuoteWorker(
        FakeFeedRunner(),
        paper_repository=repository,
        enabled_underlyings=[],
    )

    worker._process_tick(quote())

    assert [call[0] for call in repository.calls] == ["paper-a", "paper-b"]
    status = worker.status()
    assert status["seen_quotes"] == 1
    assert status["processed_account_quotes"] == 2
    assert status["filled_orders"] == 1
    assert status["waiting_orders"] == 2


def test_worker_discards_quotes_when_no_accounts_opted_in():
    repository = FakePaperRepository([])
    worker = DhanPaperQuoteWorker(
        FakeFeedRunner(),
        paper_repository=repository,
        enabled_underlyings=[],
    )

    worker._process_tick(quote())

    assert repository.calls == []
    assert worker.status()["quotes_without_enabled_accounts"] == 1


def test_worker_counts_quote_safety_rejections_without_crashing():
    class RejectingRepository(FakePaperRepository):
        def process_quote(self, account_id, tick, enabled_underlyings, *, observed_at):
            raise ValueError("Quote is stale")

    worker = DhanPaperQuoteWorker(
        FakeFeedRunner(),
        paper_repository=RejectingRepository(["paper-a"]),
        enabled_underlyings=[],
    )

    worker._process_tick(quote())

    assert worker.status()["skipped_account_quotes"] == 1
    assert worker.status()["failed_account_quotes"] == 0
    assert worker.status()["last_error"] == "Quote is stale"


def test_worker_records_database_lookup_failures():
    worker = DhanPaperQuoteWorker(
        FakeFeedRunner(),
        paper_repository=FakePaperRepository(error=RuntimeError("database unavailable")),
        enabled_underlyings=[],
    )

    worker._process_tick(quote())

    assert worker.status()["failed_account_lookups"] == 1
    assert worker.status()["last_error"] == "RuntimeError"


def test_worker_consumes_quote_queue_and_stops_cleanly():
    from queue import Queue
    from threading import Event

    class QueueFeedRunner(FakeFeedRunner):
        def __init__(self):
            self.queue = Queue()

        def get_quote_tick(self, timeout=None):
            try:
                return self.queue.get(timeout=timeout)
            except Exception:
                return None

    class SignallingRepository(FakePaperRepository):
        def __init__(self):
            super().__init__(["paper-a"])
            self.processed = Event()

        def process_quote(self, account_id, tick, enabled_underlyings, *, observed_at):
            result = super().process_quote(
                account_id, tick, enabled_underlyings, observed_at=observed_at
            )
            self.processed.set()
            return result

    feed = QueueFeedRunner()
    repository = SignallingRepository()
    worker = DhanPaperQuoteWorker(
        feed, paper_repository=repository, enabled_underlyings=[]
    )
    assert worker.start() is True
    feed.queue.put(quote())
    assert repository.processed.wait(2)
    worker.stop(timeout=2)

    assert worker.status()["status"] == "STOPPED"
    assert worker.status()["seen_quotes"] == 1


def test_worker_ignores_index_quotes_for_option_only_paper_accounts():
    repository = FakePaperRepository(["paper-a"])
    worker = DhanPaperQuoteWorker(
        FakeFeedRunner(),
        paper_repository=repository,
        enabled_underlyings=[],
    )

    worker._process_tick(quote().model_copy(update={"instrument_id": "NSE:NIFTY:INDEX"}))

    assert repository.calls == []
    assert worker.status()["ignored_non_option_quotes"] == 1
