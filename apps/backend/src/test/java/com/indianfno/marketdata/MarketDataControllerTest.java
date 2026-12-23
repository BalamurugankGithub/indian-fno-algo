package com.indianfno.marketdata;

import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(MarketDataController.class)
class MarketDataControllerTest {
    @Autowired
    private MockMvc mvc;

    @MockBean
    private TradingEngineClient tradingEngine;

    @Test
    void validationEndpointForwardsCsvAndReturnsEngineResponse() throws Exception {
        when(tradingEngine.validateCsv(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .header(HttpHeaders.CONTENT_TYPE, MediaType.APPLICATION_JSON_VALUE)
                        .body("{\"accepted_rows\":1,\"errors\":[]}"));

        mvc.perform(post("/api/v1/market-data/import/validate")
                        .contentType("text/csv")
                        .content("instrument_id,interval,timestamp,open,high,low,close,volume,source"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"accepted_rows\":1,\"errors\":[]}"));
    }

    @Test
    void strategySignalEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.generateStrategySignals(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"strategy\":{\"name\":\"EMA_CROSSOVER\"},\"count\":1}"));

        mvc.perform(post("/api/v1/strategies/ema-crossover/signals")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"instrument_id\":\"NSE:NIFTY:INDEX\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"strategy\":{\"name\":\"EMA_CROSSOVER\"},\"count\":1}"));
    }

    @Test
    void indicatorEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.calculateIndicators(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"count\":1,\"candles\":[]}"));

        mvc.perform(post("/api/v1/indicators/calculate")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"instrument_id\":\"NSE:NIFTY:INDEX\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"count\":1,\"candles\":[]}"));
    }


    @Test
    void positionSizingEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.calculatePositionSize(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"allowed\":true,\"lots\":2}"));

        mvc.perform(post("/api/v1/risk/position-size")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"direction\":\"BUY\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"allowed\":true,\"lots\":2}"));
    }

    @Test
    void derivativeBacktestEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.runDerivativeBacktest(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"contract\":{\"lot_size\":75},\"summary\":{\"trade_count\":1}}"));

        mvc.perform(post("/api/v1/backtests/derivatives/run")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"contract_id\":\"NSE:NIFTY:2027-01-28:25000:CE\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"contract\":{\"lot_size\":75},\"summary\":{\"trade_count\":1}}"));
    }

    @Test
    void backtestEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.runBacktest(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"summary\":{\"trade_count\":0}}"));

        mvc.perform(post("/api/v1/backtests/run")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"instrument_id\":\"NSE:NIFTY:INDEX\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"summary\":{\"trade_count\":0}}"));
    }

    @Test
    void contractMasterValidationEndpointForwardsCsv() throws Exception {
        when(tradingEngine.validateContractMaster(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"accepted_rows\":1}"));

        mvc.perform(post("/api/v1/contracts/import/validate")
                        .contentType("text/csv")
                        .content("instrument_id,exchange"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"accepted_rows\":1}"));
    }

    @Test
    void contractMasterImportEndpointForwardsCsv() throws Exception {
        when(tradingEngine.importContractMaster(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"upserted_contracts\":1}"));

        mvc.perform(post("/api/v1/contracts/import")
                        .contentType("text/csv")
                        .content("instrument_id,exchange"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"upserted_contracts\":1}"));
    }

    @Test
    void importEndpointPreservesTradingEngineErrorStatus() throws Exception {
        when(tradingEngine.importCsv(anyString()))
                .thenReturn(ResponseEntity.unprocessableEntity()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"detail\":\"invalid CSV\"}"));

        mvc.perform(post("/api/v1/market-data/import")
                        .contentType("text/csv")
                        .content("bad,csv"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(content().json("{\"detail\":\"invalid CSV\"}"));
    }
}
