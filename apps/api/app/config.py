from pathlib import Path
from pydantic import Field, SecretStr

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    cors_origins: str = "http://localhost:3000"
    cors_origin_regex: str = ""
    data_dir: Path = Path(__file__).resolve().parents[1] / "data" / "imerg"
    zonal_manifest_file: Path | None = None
    temperature_dir: Path = Path(__file__).resolve().parents[1] / "data" / "merra2"
    boundaries_dir: Path = Path(__file__).resolve().parents[1] / "data" / "boundaries"
    ee_project_id: str = ""
    ee_credentials_file: Path | None = None
    earthdata_token: SecretStr | None = None
    ee_timeout_seconds: int = Field(default=60, ge=1, le=120)
    ee_max_region_km2: float = Field(default=10_000_000, gt=0)
    ee_max_concurrent: int = Field(default=2, ge=1, le=8)
    cache_ttl_seconds: int = Field(default=3600, ge=1)
    cache_max_entries: int = Field(default=128, ge=1)

    @property
    def allowed_origins(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]
