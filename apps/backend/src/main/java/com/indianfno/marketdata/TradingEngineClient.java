package com.indianfno.marketdata;

import java.net.URI;
import java.time.OffsetDateTime;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.util.MultiValueMap;
import org.springframework.web.client.RestClient;
import org.springframework.web.util.UriBuilder;

@Component
public class TradingEngineClient {
    private final RestClient client;

    public TradingEngineClient(
            RestClient.Builder builder,
            @Value("${trading-engine.base-url:http://localhost:8000}") String baseUrl) {
        this.client = builder.baseUrl(baseUrl).build();
    }

    public ResponseEntity<String> validateCsv(String csv) {
        return postCsv("/api/v1/market-data/import/validate", csv);
    }

    public ResponseEntity<String> importCsv(String csv) {
        return postCsv("/api/v1/market-data/import", csv);
    }

    private ResponseEntity<String> postCsv(String path, String csv) {
        return client.post()
                .uri(path)
                .contentType(MediaType.TEXT_PLAIN)
                .header("Content-Type", "text/csv")
                .body(csv)
                .retrieve()
                .toEntity(String.class);
    }

    public ResponseEntity<String> getCandles(
            String instrumentId, String interval, OffsetDateTime start,
            OffsetDateTime end, int limit) {
        URI uri = client.get()
                .uri(builder -> builder.path("/api/v1/market-data/candles")
                        .queryParam("instrument_id", instrumentId)
                        .queryParam("interval", interval)
                        .queryParam("start", start)
                        .queryParam("end", end)
                        .queryParam("limit", limit)
                        .build())
                .retrieve()
                .toBodilessEntity()
                .getHeaders()
                .getLocation();
        return client.get().uri(uri).retrieve().toEntity(String.class);
    }

    public ResponseEntity<String> getUnderlyings() {
        return client.get().uri("/api/v1/universe/underlyings")
                .retrieve().toEntity(String.class);
    }
}
