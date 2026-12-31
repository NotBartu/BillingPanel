from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")

    DATABASE_URL: str
    SECRET_KEY: str
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_ADMIN_CHAT_ID: str = ""
    HOSTER_SELECTEL_TOKEN: str = ""
    HOSTER_CLOUDRU_TOKEN: str = ""
    HOSTER_FIRSTVDS_API_KEY: str = ""


settings = Settings()
