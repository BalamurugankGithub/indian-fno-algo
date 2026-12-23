# ADR 0001: Modular monorepo

- **Status:** Accepted
- **Decision:** Keep React, Spring Boot, Python, contracts, infrastructure, and tests in one repository.
- **Reason:** A monorepo simplifies coordinated changes and local development while preserving module boundaries.
- **Consequences:** CI validates each application independently. Split repositories only when scale or team ownership justifies it.
