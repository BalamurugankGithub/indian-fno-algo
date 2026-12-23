package com.indianfno.marketdata;

import java.time.OffsetDateTime;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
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

    @GetMapping("/market-data/candles")
    public ResponseEntity<String> candles(
            @RequestParam("instrument_id") String instrumentId,
            @RequestParam String interval,
            @RequestParam OffsetDateTime start,
            @RequestParam OffsetDateTime end,
            @RequestParam(defaultValue = "50000") int limit) {
        return forward(tradingEngine.getCandles(instrumentId, interval, start, end, limit));
    }

    @PostMapping(value = "/indicators/calculate", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> calculateIndicators(@RequestBody String requestJson) {
        return forward(tradingEngine.calculateIndicators(requestJson));
    }

    @PostMapping(value = "/backtests/run", consumes = MediaType.APPLICATION_JSON_VALUE)\n    public ResponseEntity<String> runBacktest(@RequestBody String requestJson) {\n        return forward(tradingEngine.runBacktest(requestJson));\n    }\n\n    @GetMapping("/universe/underlyings")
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
