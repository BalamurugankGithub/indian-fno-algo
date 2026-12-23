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

    public ResponseEntity<String> calculateIndicators(String requestJson) {
        return execute(client.post()
                .uri("/api/v1/indicators/calculate")
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestJson));
    }

    public ResponseEntity<String> runBacktest(String requestJson) {\n        return execute(client.post()\n                .uri("/api/v1/backtests/run")\n                .contentType(MediaType.APPLICATION_JSON)\n                .body(requestJson));\n    }\n\n    public ResponseEntity<String> getUnderlyings() {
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
