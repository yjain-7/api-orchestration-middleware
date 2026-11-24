from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres"
    DIRECT_URL: str | None = None
    SECRET_KEY: str = "dev-secret-key-change-in-production-32bytes"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    MASTER_ENCRYPTION_KEY: str = "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"
    ENCRYPTION_KEY_ID: str = "k1"

    @property
    def encryption_key_bytes(self) -> bytes:
        if len(self.MASTER_ENCRYPTION_KEY) == 64:
            return bytes.fromhex(self.MASTER_ENCRYPTION_KEY)
        if len(self.MASTER_ENCRYPTION_KEY) == 32:
            return self.MASTER_ENCRYPTION_KEY.encode("utf-8")
        raise ValueError("MASTER_ENCRYPTION_KEY must be 32 bytes or 64 hex chars")


settings = Settings()
