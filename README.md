# NIFDA AI — Deterministic Macro & Cross-Asset Fundamental Intelligence Engine

NIFDA AI is a zero-dependency, deterministic macroeconomic intelligence system that translates economic data releases and central bank policy communications into explainable directional biases (`BULLISH` / `BEARISH` / `NEUTRAL`) and quantitative conviction scores (`0.00–1.00`) across major currencies (`USD`, `EUR`, `GBP`, `JPY`), FX pairs (`EURUSD`, `GBPUSD`, `USDJPY`, `EURJPY`, `GBPJPY`, `EURGBP`), Gold (`XAUUSD`), and `US_EQUITIES`.

NIFDA AI produces **fundamental intelligence only**—no trade entries, stop losses, or automated execution.

---

## Architecture Pipeline

1. **Ingestion & Normalization (`ingestion/`)**
   - `LivePublicCalendarAdapter`: Fetches weekly macro releases without requiring API keys and deduplicates via `SeenEventTracker`.
   - `CentralBankRSSAdapter`: Parses Fed, ECB, BoE, and BoJ RSS feeds into structured policy signals.
   - `FREDAdapter`: Optional St. Louis FRED API ingestion when `FRED_API_KEY` is configured.
2. **Release & Regime Intelligence (`intelligence/`)**
   - `ReleaseAnalyzer`: Scores Actual vs. Forecast surprises while respecting inverse indicators (`UNRATE`, `EUR_UNRATE`, `GBP_UNRATE`, `JPY_UNRATE`).
   - `MacroContext` & `MacroScorer`: Append-only historical audit log with latest-observation revision resolution and recency decay.
   - `CurrencyMacroEngine` & `FXMatrixEngine`: Computes currency strength profiles and relative-strength FX/cross-asset spreads.
   - `EventShockEngine` & `SynthesisEngine`: Isolates fast intraday release shocks (6h window, 1.5h half-life) and reconciles them against slow structural regimes (`CONFIRMED`, `SHOCK_DRIVEN`, `CONFLICTED`).
3. **Persistence, Audit Journal & Delivery (`alerts/`, `daemon.py`, `dashboard.py`)**
   - `SnapshotStore` & `AuditJournal`: Persists JSON snapshots, detects bias flips, and logs signals to `.nifda_state/signal_audit_journal.csv` and `.nifda_state/latest_desk_matrix.csv`.
   - `BriefingAndAlertEngine`: Formats London / New York session briefings and dispatches Telegram alerts on bias flips.

---

## Quickstart Commands

### 1. Run a Single Session Briefing
```powershell
python main.py --session "LONDON / NEW YORK"