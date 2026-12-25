package com.indianfno.marketdata;

import java.time.OffsetDateTime;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1")
public class MarketDataController {
    private final TradingEngineClient tradingEngine;

    public MarketDataController(TradingEngineClient tradingEngine) {
        this.tradingEngine = tradingEngine;
    }

    @PostMapping(value = "/market-data/import/validate", consumes = {
            "text/csv", "text/plain", "application/csv"})
    public ResponseEntity<String> validateCsv(@RequestBody String csv) {
        return forward(tradingEngine.validateCsv(csv));
    }

    @PostMapping(value = "/market-data/import", consumes = {
            "text/csv", "text/plain", "application/csv"})
    public ResponseEntity<String> importCsv(@RequestBody String csv) {
        return forward(tradingEngine.importCsv(csv));
    }

    @PostMapping(value = "/contracts/import/validate", consumes = {
            "text/csv", "text/plain", "application/csv"})
    public ResponseEntity<String> validateContractMaster(@RequestBody String csv) {
        return forward(tradingEngine.validateContractMaster(csv));
    }

    @PostMapping(value = "/contracts/import", consumes = {
            "text/csv", "text/plain", "application/csv"})
    public ResponseEntity<String> importContractMaster(@RequestBody String csv) {
        return forward(tradingEngine.importContractMaster(csv));
    }

    @PostMapping(value = "/contracts/select-option", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> selectOptionContract(@RequestBody String requestJson) {
        return forward(tradingEngine.selectOptionContract(requestJson));
    }

    @GetMapping("/contracts")
    public ResponseEntity<String> contracts(
            @RequestParam(required = false) String underlying,
            @RequestParam(required = false) String expiry,
            @RequestParam(name = "instrument_type", required = false) String instrumentType,
            @RequestParam(name = "option_type", required = false) String optionType,
            @RequestParam(name = "strike_price", required = false) String strikePrice) {
        return forward(tradingEngine.getContracts(underlying, expiry, instrumentType, optionType, strikePrice));
    }

    @GetMapping("/market-data/candles")
    public ResponseEntity<String> candles(
            @RequestParam("instrument_id") String instrumentId,
            @RequestParam String interval,
            @RequestParam OffsetDateTime start,
            @RequestParam OffsetDateTime end,
            @RequestParam(defaultValue = "50000") int limit) {
        return forward(tradingEngine.getCandles(instrumentId, interval, start, end, limit));
    }

    @PostMapping(value = "/strategies/ema-crossover/signals", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> generateStrategySignals(@RequestBody String requestJson) {
        return forward(tradingEngine.generateStrategySignals(requestJson));
    }

    @PostMapping(value = "/strategies/confluence/signals", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> generateConfluenceStrategySignals(@RequestBody String requestJson) {
        return forward(tradingEngine.generateConfluenceStrategySignals(requestJson));
    }

    @PostMapping(value = "/indicators/calculate", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> calculateIndicators(@RequestBody String requestJson) {
        return forward(tradingEngine.calculateIndicators(requestJson));
    }

    @PostMapping(value = "/risk/position-size", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> calculatePositionSize(@RequestBody String requestJson) {
        return forward(tradingEngine.calculatePositionSize(requestJson));
    }

    @PostMapping(value = "/backtests/run", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> runBacktest(@RequestBody String requestJson) {
        return forward(tradingEngine.runBacktest(requestJson));
    }

    @PostMapping(value = "/backtests/confluence/walk-forward", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> runConfluenceWalkForwardBacktest(@RequestBody String requestJson) {
        return forward(tradingEngine.runConfluenceWalkForwardBacktest(requestJson));
    }

    @PostMapping(value = "/backtests/derivatives/confluence/run", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> runConfluenceDerivativeBacktest(@RequestBody String requestJson) {
        return forward(tradingEngine.runConfluenceDerivativeBacktest(requestJson));
    }

    @PostMapping(value = "/backtests/confluence/run", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> runConfluenceBacktest(@RequestBody String requestJson) {
        return forward(tradingEngine.runConfluenceBacktest(requestJson));
    }

    @PostMapping(value = "/backtests/derivatives/run", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> runDerivativeBacktest(@RequestBody String requestJson) {
        return forward(tradingEngine.runDerivativeBacktest(requestJson));
    }

    @PostMapping(value = "/paper/accounts", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> createPaperAccount(@RequestBody String requestJson) {
        return forward(tradingEngine.createPaperAccount(requestJson));
    }

    @PostMapping(value = "/paper/orders/entry", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> submitPaperEntry(@RequestBody String requestJson) {
        return forward(tradingEngine.submitPaperEntry(requestJson));
    }

    @PostMapping(value = "/paper/orders/exit", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> submitPaperExit(@RequestBody String requestJson) {
        return forward(tradingEngine.submitPaperExit(requestJson));
    }

    @PostMapping(value = "/market-data/replay/paper", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> replayPaperMarketData(@RequestBody String requestJson) {
        return forward(tradingEngine.replayPaperMarketData(requestJson));
    }

    @PostMapping(value = "/paper/market-data/process", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> processPaperCandle(@RequestBody String requestJson) {
        return forward(tradingEngine.processPaperCandle(requestJson));
    }

    @GetMapping("/paper/accounts/{accountId}")
    public ResponseEntity<String> paperAccount(@PathVariable String accountId) {
        return forward(tradingEngine.getPaperAccount(accountId));
    }

    @GetMapping("/paper/accounts/{accountId}/orders")
    public ResponseEntity<String> paperOrders(@PathVariable String accountId) {
        return forward(tradingEngine.getPaperOrders(accountId));
    }

    @GetMapping("/paper/accounts/{accountId}/positions")
    public ResponseEntity<String> paperPositions(
            @PathVariable String accountId,
            @RequestParam(defaultValue = "true") boolean openOnly) {
        return forward(tradingEngine.getPaperPositions(accountId, openOnly));
    }

    @GetMapping("/providers/status")
    public ResponseEntity<String> providerStatus() {
        return forward(tradingEngine.getProviderStatus());
    }

    @GetMapping("/universe/underlyings")
    public ResponseEntity<String> underlyings() {
        return forward(tradingEngine.getUnderlyings());
    }

    private ResponseEntity<String> forward(ResponseEntity<String> response) {
        return ResponseEntity.status(response.getStatusCode())
                .contentType(response.getHeaders().getContentType() == null
                        ? MediaType.APPLICATION_JSON : response.getHeaders().getContentType())
                .body(response.getBody());
    }
}
