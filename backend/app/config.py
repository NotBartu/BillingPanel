from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")

    DATABASE_URL: str
    SECRET_KEY: str
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_ADMIN_CHAT_ID: str = ""
    PANEL_URL: str = "https://billing.batrak.men"
    SELECTEL_API_TOKEN: str = ""
    SELECTEL_SERVICE_USER: str = ""
    SELECTEL_SERVICE_PASSWORD: str = ""
    SELECTEL_ACCOUNT_ID: str = ""
    SELECTEL_PROJECTS: str = ""
    CLOUD_RU_KEY_ID: str = ""
    CLOUD_RU_SECRET_ID: str = ""
    CLOUD_RU_AGREEMENT_ID: str = ""
    FIRST_VDS_LOGIN: str = ""
    FIRST_VDS_PASSWORD: str = ""
    SYNC_INTERVAL_MINUTES: int = 360
    SYNC_LOOKBACK_DAYS: int = 30
    ALERT_BALANCE_RUB: float = 500.0
    ALERT_DAYS_LEFT: float = 3.0
    ALERT_CHECK_HOUR: int = 9
    CHARGE_REMIND_DAYS: int = 3
    SYNC_FAIL_ALERT_THRESHOLD: int = 2
    SYNC_FAIL_ALERT_COOLDOWN_HOURS: int = 24
    LOGIN_MAX_FAILURES: int = 5
    LOGIN_WINDOW_SECONDS: int = 300
    NOTIFY_TOPUPS: bool = True


settings = Settings()
