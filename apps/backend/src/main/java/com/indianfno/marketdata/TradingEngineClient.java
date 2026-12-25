package com.indianfno.marketdata;

import java.nio.charset.StandardCharsets;
import java.time.OffsetDateTime;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

@Component
public class TradingEngineClient {
    private final RestClient client;

    public TradingEngineClient(
            RestClient.Builder builder,
            @Value("${trading-engine.base-url:http://localhost:8000}") String baseUrl) {
        this.client = builder.baseUrl(baseUrl).build();
    }

    public ResponseEntity<String> validateCsv(String csv) {
        return execute(client.post()
                .uri("/api/v1/market-data/import/validate")
                .contentType(MediaType.parseMediaType("text/csv"))
                .body(csv));
    }

    public ResponseEntity<String> importCsv(String csv) {
        return execute(client.post()
                .uri("/api/v1/market-data/import")
                .contentType(MediaType.parseMediaType("text/csv"))
                .body(csv));
    }

    public ResponseEntity<String> validateContractMaster(String csv) {
        return execute(client.post()
                .uri("/api/v1/contracts/import/validate")
                .contentType(MediaType.parseMediaType("text/csv"))
                .body(csv));
    }

    public ResponseEntity<String> importContractMaster(String csv) {
        return execute(client.post()
                .uri("/api/v1/contracts/import")
                .contentType(MediaType.parseMediaType("text/csv"))
                .body(csv));
    }

    public ResponseEntity<String> selectOptionContract(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/contracts/select-option")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> getContracts(
            String underlying, String expiry, String instrumentType, String optionType, String strikePrice) {
        return execute(client.get()
                .uri(builder -> builder.path("/api/v1/contracts")
                        .queryParamIfPresent("underlying", java.util.Optional.ofNullable(underlying))
                        .queryParamIfPresent("expiry", java.util.Optional.ofNullable(expiry))
                        .queryParamIfPresent("instrument_type", java.util.Optional.ofNullable(instrumentType))
                        .queryParamIfPresent("option_type", java.util.Optional.ofNullable(optionType))
                        .queryParamIfPresent("strike_price", java.util.Optional.ofNullable(strikePrice))
                        .build()));
    }

    public ResponseEntity<String> getCandles(
            String instrumentId, String interval, OffsetDateTime start,
            OffsetDateTime end, int limit) {
        return execute(client.get()
                .uri(builder -> builder.path("/api/v1/market-data/candles")
                        .queryParam("instrument_id", instrumentId)
                        .queryParam("interval", interval)
                        .queryParam("start", start)
                        .queryParam("end", end)
                        .queryParam("limit", limit)
                        .build()));
    }

    public ResponseEntity<String> generateStrategySignals(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/strategies/ema-crossover/signals")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> generateConfluenceStrategySignals(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/strategies/confluence/signals")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> calculateIndicators(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/indicators/calculate")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> calculatePositionSize(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/risk/position-size")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> runBacktest(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/backtests/run")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> runConfluenceWalkForwardBacktest(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/backtests/confluence/walk-forward")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> runConfluenceDerivativeBacktest(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/backtests/derivatives/confluence/run")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> runConfluenceBacktest(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/backtests/confluence/run")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> runDerivativeBacktest(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/backtests/derivatives/run")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> createPaperAccount(String requestJson) {
        return execute(client.post().uri("/api/v1/paper/accounts")
                .contentType(MediaType.APPLICATION_JSON).body(requestJson));
    }

    public ResponseEntity<String> submitPaperEntry(String requestJson) {
        return execute(client.post().uri("/api/v1/paper/orders/entry")
                .contentType(MediaType.APPLICATION_JSON).body(requestJson));
    }

    public ResponseEntity<String> submitPaperExit(String requestJson) {
        return execute(client.post().uri("/api/v1/paper/orders/exit")
                .contentType(MediaType.APPLICATION_JSON).body(requestJson));
    }

    public ResponseEntity<String> replayPaperMarketData(String requestJson) {
        return execute(client.post().uri("/api/v1/market-data/replay/paper")
                .contentType(MediaType.APPLICATION_JSON).body(requestJson));
    }

    public ResponseEntity<String> processPaperCandle(String requestJson) {
        return execute(client.post().uri("/api/v1/paper/market-data/process")
                .contentType(MediaType.APPLICATION_JSON).body(requestJson));
    }

    public ResponseEntity<String> getPaperAccount(String accountId) {
        return execute(client.get().uri("/api/v1/paper/accounts/{accountId}", accountId));
    }

    public ResponseEntity<String> getPaperOrders(String accountId) {
        return execute(client.get().uri("/api/v1/paper/accounts/{accountId}/orders", accountId));
    }

    public ResponseEntity<String> getPaperPositions(String accountId, boolean openOnly) {
        return execute(client.get().uri(builder -> builder
                .path("/api/v1/paper/accounts/{accountId}/positions")
                .queryParam("open_only", openOnly)
                .build(accountId)));
    }

    public ResponseEntity<String> getProviderStatus() {
        return execute(client.get().uri("/api/v1/providers/status"));
    }

    public ResponseEntity<String> getUnderlyings() {
        return execute(client.get().uri("/api/v1/universe/underlyings"));
    }

    private ResponseEntity<String> execute(RestClient.RequestHeadersSpec<?> request) {
        return request.exchange((clientRequest, clientResponse) -> {
            String body = new String(clientResponse.getBody().readAllBytes(), StandardCharsets.UTF_8);
            MediaType contentType = clientResponse.getHeaders().getContentType();
            return ResponseEntity.status(clientResponse.getStatusCode())
                    .contentType(contentType == null ? MediaType.APPLICATION_JSON : contentType)
                    .body(body);
        });
    }
}
