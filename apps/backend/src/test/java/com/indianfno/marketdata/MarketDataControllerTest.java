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
    void providerStatusEndpointForwardsReadinessWithoutCredentials() throws Exception {
        when(tradingEngine.getProviderStatus())
                .thenReturn(ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON)
                        .body("{\"providers\":[{\"provider_id\":\"DHAN\",\"readiness\":\"DISABLED\"}]}"));

        mvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get("/api/v1/providers/status"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"providers\":[{\"provider_id\":\"DHAN\",\"readiness\":\"DISABLED\"}]}"));
    }

    @Test
    void paperAccountCreationForwardsJsonRequest() throws Exception {
        when(tradingEngine.createPaperAccount(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"account_id\":\"paper-1\",\"available_cash\":\"100000\"}"));

        mvc.perform(post("/api/v1/paper/accounts")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"account_id\":\"paper-1\",\"starting_capital\":\"100000\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"account_id\":\"paper-1\",\"available_cash\":\"100000\"}"));
    }

    @Test
    void paperEntryOrderForwardsJsonRequest() throws Exception {
        when(tradingEngine.submitPaperEntry(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"order_id\":\"order-1\",\"status\":\"PENDING\"}"));

        mvc.perform(post("/api/v1/paper/orders/entry")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"account_id\":\"paper-1\",\"client_order_id\":\"c1\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"order_id\":\"order-1\",\"status\":\"PENDING\"}"));
    }

    @Test
    void marketDataReplayEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.replayPaperMarketData(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"status\":\"REPLAYED\",\"execution_mode\":\"PAPER_ONLY\"}"));

        mvc.perform(post("/api/v1/market-data/replay/paper")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"account_id\":\"paper-1\",\"instrument_id\":\"NSE:NIFTY:INDEX\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"status\":\"REPLAYED\",\"execution_mode\":\"PAPER_ONLY\"}"));
    }

    @Test
    void paperCandleProcessingForwardsJsonRequest() throws Exception {
        when(tradingEngine.processPaperCandle(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"filled_order_ids\":[\"order-1\"],\"rejected_orders\":[]}"));

        mvc.perform(post("/api/v1/paper/market-data/process")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"account_id\":\"paper-1\",\"candle\":{}}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"filled_order_ids\":[\"order-1\"],\"rejected_orders\":[]}"));
    }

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

    @Test
    void confluenceStrategySignalEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.generateConfluenceStrategySignals(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"strategy\":{\"name\":\"EMA_RSI_VWAP_ATR_CONFLUENCE\"},\"count\":1}"));

        mvc.perform(post("/api/v1/strategies/confluence/signals")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"instrument_id\":\"NSE:NIFTY:INDEX\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"strategy\":{\"name\":\"EMA_RSI_VWAP_ATR_CONFLUENCE\"},\"count\":1}"));
    }


    @Test
    void confluenceBacktestEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.runConfluenceBacktest(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"summary\":{\"trade_count\":1},\"execution_assumptions\":{\"execution_mode\":\"BACKTEST_ONLY\"}}"));

        mvc.perform(post("/api/v1/backtests/confluence/run")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"strategy\":{},\"starting_capital\":\"100000\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"summary\":{\"trade_count\":1},\"execution_assumptions\":{\"execution_mode\":\"BACKTEST_ONLY\"}}"));
    }


    @Test
    void confluenceDerivativeBacktestEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.runConfluenceDerivativeBacktest(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"contract\":{\"lot_size\":65},\"summary\":{\"trade_count\":1}}"));

        mvc.perform(post("/api/v1/backtests/derivatives/confluence/run")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"contract_id\":\"NSE:NIFTY:2027-01-28:25000:CE\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"contract\":{\"lot_size\":65},\"summary\":{\"trade_count\":1}}"));
    }


    @Test
    void optionContractSelectionEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.selectOptionContract(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"selection_method\":\"NEAREST_EXPIRY_ATM\",\"selected_contract\":{\"lot_size\":65}}"));

        mvc.perform(post("/api/v1/contracts/select-option")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"underlying\":\"NIFTY\",\"option_type\":\"CE\",\"spot_price\":\"22000\"}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"selection_method\":\"NEAREST_EXPIRY_ATM\",\"selected_contract\":{\"lot_size\":65}}"));
    }


    @Test
    void confluenceWalkForwardEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.runConfluenceWalkForwardBacktest(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\"fold_count\":2,\"out_of_sample_summary\":{\"trade_count\":4}}"));

        mvc.perform(post("/api/v1/backtests/confluence/walk-forward")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"training_bars\":50,\"testing_bars\":20}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\"fold_count\":2,\"out_of_sample_summary\":{\"trade_count\":4}}"));
    }


    @Test
    void confluenceWalkForwardEndpointForwardsJsonRequest() throws Exception {
        when(tradingEngine.runConfluenceWalkForwardBacktest(anyString()))
                .thenReturn(ResponseEntity.ok()
                        .contentType(MediaType.APPLICATION_JSON)
                        .body("{\\"fold_count\\":2,\\"out_of_sample_summary\\":{\\"trade_count\\":4}}"));

        mvc.perform(post("/api/v1/backtests/confluence/walk-forward")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\\"training_bars\\":50,\\"testing_bars\\":20}"))
                .andExpect(status().isOk())
                .andExpect(content().json("{\\"fold_count\\":2,\\"out_of_sample_summary\\":{\\"trade_count\\":4}}"));
    }

}
