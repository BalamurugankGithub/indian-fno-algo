-- Retire the unused NSE-only F&O contract-master and Bhavcopy staging workflow.
-- Existing databases must apply this migration explicitly; init scripts only run
-- when PostgreSQL initializes a new data directory.
DROP TABLE IF EXISTS nse_fo_bhavcopy_rows;
DROP TABLE IF EXISTS nse_fo_bhavcopy_imports;
DROP TABLE IF EXISTS nse_fo_contract_master_rows;
DROP TABLE IF EXISTS nse_fo_contract_master_imports;
