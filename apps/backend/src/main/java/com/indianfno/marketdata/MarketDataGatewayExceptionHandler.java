package com.indianfno.marketdata;

import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.client.ResourceAccessException;

@RestControllerAdvice
public class MarketDataGatewayExceptionHandler {
    @ExceptionHandler(ResourceAccessException.class)
    public ResponseEntity<Map<String, String>> tradingEngineUnavailable(ResourceAccessException exception) {
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
                .body(Map.of(
                        "error", "TRADING_ENGINE_UNAVAILABLE",
                        "message", "The quantitative engine is unavailable. No market-data operation was completed."));
    }
}
