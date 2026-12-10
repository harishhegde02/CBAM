import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

class Settings(BaseSettings):
    PROJECT_NAME: str = "CBAM-Ready Emissions Passport"
    PROJECT_VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    # Base Paths
    BASE_DIR: Path = BASE_DIR
    DATA_DIR: Path = BASE_DIR / "data"
    UPLOAD_DIR: Path = BASE_DIR / "data" / "uploads"
    SAMPLE_DOCS_DIR: Path = BASE_DIR / "data" / "sample_docs"
    REPORT_OUTPUT_DIR: Path = BASE_DIR / "data" / "reports"
    RAG_DATA_DIR: Path = BASE_DIR / "data" / "regulatory_docs"
    FAISS_INDEX_DIR: Path = BASE_DIR / "data" / "faiss_index"

    # SQLite Database
    DATABASE_URL: str = f"sqlite:///{BASE_DIR}/data/cbam_passport.db"

    # LLM Settings (OpenAI / Ollama / Open-source fallback)
    LLM_PROVIDER: str = "local"  # "local", "ollama", "openai"
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "llama3")

    # Data-quality label thresholds (Task 3). PLACEHOLDERS to agree with the mentor:
    # A = all measured, B = fallback share below DQ_C_THRESHOLD, C = at or above it.
    DQ_C_THRESHOLD: float = 0.20

    # Fixed tolerances (+/- fraction at 95 %) for measured inputs in the Monte Carlo.
    # Fallback inputs use the distribution stored on their register row instead.
    MC_TOL_ELECTRICITY: float = 0.02
    MC_TOL_FUEL: float = 0.05
    MC_TOL_PRECURSOR: float = 0.03
    MC_TOL_MEASURED_FACTOR: float = 0.0  # document-backed factors are taken as stated unless a tolerance is given
    MC_TOL_PROCESS_DIRECT: float = 0.05
    MC_DEFAULT_SEED: int = 42
    MC_DEFAULT_ITERATIONS: int = 5000

    # Carbon-reduction tips (Priority 2): the size of each illustrative lever.
    # Every saving is recalculated by the engine; these only set the "what if".
    TIP_ELECTRICITY_CUT: float = 0.10
    TIP_PPA_SHARE: float = 0.50
    TIP_PPA_EF: float = 0.0  # tCO2/MWh assumed for renewable PPA electricity
    TIP_FUEL_CUT: float = 0.10
    TIP_SUPPLIER_SEE_CUT: float = 0.20
    TIP_PRECURSOR_YIELD: float = 0.02
    TIP_SWITCH_TO_FUEL: str = "natural_gas"
    SENSITIVITY_SWING: float = 0.10  # +/- 10 % one-at-a-time

    # ------------------------------------------------------------------
    # Priority 3: CBAM compliance monitor. Regulatory constants with sources.
    # ------------------------------------------------------------------
    # De minimis: 50 t per EU importer per calendar year, cumulative over all CBAM
    # goods except electricity and hydrogen. Regulation (EU) 2025/2083 amending
    # Reg. (EU) 2023/956, Art. 2a. Above it ALL that importer's CBAM imports of the
    # year are liable, and it must be an authorised declarant before exceeding it.
    CBAM_DE_MINIMIS_T: float = 50.0
    # CN prefixes left out of the 50 t count (electricity 2716, hydrogen 2804 10).
    CBAM_DE_MINIMIS_EXCLUDED_CN: tuple = ("2716", "280410")
    # Alert levels as a share of the threshold (project choice, not regulation).
    THRESHOLD_INFO: float = 0.70
    THRESHOLD_WARNING: float = 0.90
    THRESHOLD_CRITICAL: float = 1.00
    # First year of the definitive period (certificates are owed from 2026 imports).
    CBAM_DEFINITIVE_START_YEAR: int = 2026

    # Penalty for an authorised declarant that does not surrender certificates:
    # EUR 100 per tCO2e not covered, indexed to EU consumer prices (Reg. 2023/956
    # Art. 26(1), referring to Directive 2003/87/EC Art. 16(3)). Index factor is a
    # user input; 1.0 = unindexed. Paying it does not remove the surrender obligation.
    PENALTY_AUTHORISED_EUR_PER_T: float = 100.0
    PENALTY_INFLATION_INDEX: float = 1.0
    # Penalty for importing without authorisation: 3 to 5 times the above, i.e.
    # EUR 300-500 per tCO2e on ALL embedded emissions of that year's imports.
    # Paying it exempts the importer from declaration and certificate surrender for
    # those imports (so nothing is "still owed").
    # VERIFY against EUR-Lex Art. 26(2a) of Reg. (EU) 2023/956 as amended by Reg. (EU) 2025/2083.
    PENALTY_UNAUTHORISED_MIN_EUR_PER_T: float = 300.0
    PENALTY_UNAUTHORISED_MAX_EUR_PER_T: float = 500.0

    # Deadlines (Reg. 2025/2083): declaration + surrender for year N by 30 Sep N+1
    # (first: 30 Sep 2027 for 2026). Certificate sales on the common platform start
    # 1 Feb 2027. 2026 prices are quarterly, published in the first calendar week
    # after the quarter (VERIFY the exact day each quarter); weekly from 2027.
    DECLARATION_DUE_MONTH: int = 9
    DECLARATION_DUE_DAY: int = 30
    CERTIFICATE_SALES_START: str = "2027-02-01"
    PRICE_PUBLICATION_DAYS_AFTER_QUARTER: int = 7
    # Deadlines within this many days create an in-app notification.
    DEADLINE_NOTIFY_DAYS: int = 60

    # Bill anomaly detection (project choice): robust z-score on median/MAD and the
    # change against the previous period. Needs this many periods of history.
    ANOMALY_Z_THRESHOLD: float = 3.5
    ANOMALY_PCT_CHANGE: float = 0.40
    ANOMALY_MIN_PERIODS: int = 4
    # Year-end forecast: a linear trend is added from this many months of data.
    FORECAST_LINEAR_MIN_MONTHS: int = 4

    # Optional e-mail for notifications. Disabled by default; nothing is sent in tests.
    SMTP_ENABLED: bool = False
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    NOTIFY_EMAIL_TO: str = ""

    # Embeddings
    EMBEDDING_MODEL_NAME: str = "all-MiniLM-L6-v2"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()

# Ensure runtime directories exist
for path in [
    settings.DATA_DIR,
    settings.UPLOAD_DIR,
    settings.SAMPLE_DOCS_DIR,
    settings.REPORT_OUTPUT_DIR,
    settings.RAG_DATA_DIR,
    settings.FAISS_INDEX_DIR,
]:
    path.mkdir(parents=True, exist_ok=True)
