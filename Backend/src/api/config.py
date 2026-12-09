import os
import sys
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field, field_validator, model_validator


def _load_env_file() -> None:
    """Lightweight pure-Python .env file loader for secure local configuration."""
    base_dir = Path(__file__).resolve().parent.parent.parent
    for candidate in [
        base_dir / "Backend" / ".env",
        base_dir / ".env",
        Path.cwd() / "Backend" / ".env",
        Path.cwd() / ".env",
    ]:
        if candidate.exists() and candidate.is_file():
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            k, v = line.split("=", 1)
                            k = k.strip()
                            v = v.strip().strip("'\"")
                            if k not in os.environ:
                                os.environ[k] = v
            except OSError:
                pass
            break


_load_env_file()


class Settings(BaseModel):
    DEFAULT_INSECURE_SECRET: ClassVar[str] = "jfll-lead-sourcing-secret-key-2026-enterprise"

    env: str = Field(default_factory=lambda: os.getenv("ENV", "local"))
    floci_endpoint: str = Field(default_factory=lambda: os.getenv("FLOCI_ENDPOINT", "localhost:4566"))
    dsql_endpoint: str | None = Field(default_factory=lambda: os.getenv("DSQL_ENDPOINT"))
    aws_region: str = Field(default_factory=lambda: os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-southeast-2")
    s3_bucket: str = Field(default_factory=lambda: os.getenv("S3_DATA_BUCKET") or os.getenv("S3_BUCKET") or "jfll-leadforge-data")
    parquet_key: str = Field(default_factory=lambda: os.getenv("PARQUET_KEY", "leads/active_customers_leads_zstd.parquet"))
    aws_access_key_id: str = Field(default_factory=lambda: os.getenv("AWS_ACCESS_KEY_ID", "test"))
    aws_secret_access_key: str = Field(default_factory=lambda: os.getenv("AWS_SECRET_ACCESS_KEY", "test"))
    api_host: str = Field(default_factory=lambda: os.getenv("API_HOST", "127.0.0.1" if os.getenv("ENV") == "local" else "0.0.0.0"))
    api_port: int = Field(default_factory=lambda: int(os.getenv("API_PORT", "8000")))
    auth_secret_key: str = Field(default_factory=lambda: os.getenv("AUTH_SECRET_KEY", "jfll-lead-sourcing-secret-key-2026-enterprise"))
    auth_token_expire_hours: int = Field(default_factory=lambda: int(os.getenv("AUTH_TOKEN_EXPIRE_HOURS", "24")))
    allow_dev_auth_bypass: bool = Field(
        default_factory=lambda: os.getenv(
            "ALLOW_DEV_AUTH_BYPASS",
            "true" if ("pytest" in sys.modules or os.getenv("PYTEST_CURRENT_TEST")) else "false",
        ).lower()
        == "true"
    )
    default_user_email: str = Field(default_factory=lambda: os.getenv("DEFAULT_USER_EMAIL", "team@jfll.com"))
    default_user_name: str = Field(default_factory=lambda: os.getenv("DEFAULT_USER_NAME", "JFLL Team Member"))
    default_user_role: str = Field(default_factory=lambda: os.getenv("DEFAULT_USER_ROLE", "Internal Team"))
    user_profiles_json: str = Field(default_factory=lambda: os.getenv("AUTH_USER_PROFILES_JSON", ""))
    allowed_emails: list[str] = Field(
        default_factory=lambda: [
            e.strip().lower()
            for e in os.getenv(
                "ALLOWED_EMAILS",
                "admin@jfll.com,team@jfll.com",
            ).split(",")
            if e.strip()
        ]
    )

    @field_validator("allowed_emails", mode="before")
    @classmethod
    def parse_allowed_emails(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return [e.strip().lower() for e in v.split(",") if e.strip()]
        if isinstance(v, list):
            return [str(e).strip().lower() for e in v if str(e).strip()]
        return v

    @model_validator(mode="after")
    def validate_production_security(self):
        is_lambda = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
        if self.env == "production" or is_lambda:
            self.allow_dev_auth_bypass = False
            secret = (self.auth_secret_key or "").strip()
            if not secret or secret == self.DEFAULT_INSECURE_SECRET or len(secret) < 32:
                raise ValueError(
                    "CRITICAL SECURITY CONFIGURATION ERROR: AUTH_SECRET_KEY must be set to a secure, "
                    "high-entropy secret (>=32 chars) in production and AWS Lambda environments. "
                    "Using the default placeholder or a short secret is disallowed."
                )
        return self

    cache_dir: Path = Field(
        default_factory=lambda: Path(os.getenv("S3_CACHE_DIR", "/tmp/lead_cache" if os.getenv("AWS_LAMBDA_FUNCTION_NAME") else str(Path(__file__).resolve().parent.parent.parent / "data" / "processed")))
    )

    DATASET_FILES: ClassVar[dict[str, str]] = {
        "active": "active_customers_leads_zstd.parquet",
        "inactive": "inactive_customers_leads_zstd.parquet",
        "all_customers": "all_customers_leads_zstd.parquet",
        "datamyne": "datamyne_leads_zstd.parquet",
        "datamyne_valid": "datamyne_valid_leads_zstd.parquet",
        "datamyne_missing": "datamyne_missing_leads_zstd.parquet",
        "datamyne_tiers": "datamyne_tier_segments_zstd.parquet",
        "datamyne_brazil": "datamyne_brazil_leads_zstd.parquet",
        "datamyne_turkey": "datamyne_turkey_leads_zstd.parquet",
        "apollo": "apollo_freight_leads_zstd.parquet",
        "apollo_contacts_profile": "apollo_freight_contacts_with_company_profile.parquet",
        "apollo_contacts_unprofiled": "apollo_freight_contacts_without_company_profile.parquet",
        "client_tax_cross_reference": "client_tax_cross_reference_zstd.parquet",
    }

    @property
    def local_parquet_path(self) -> Path:
        base_dir = Path(__file__).resolve().parent.parent.parent
        return base_dir / "data" / "processed" / "active_customers_leads_zstd.parquet"

    @property
    def s3_uri(self) -> str:
        return f"s3://{self.s3_bucket}/{self.parquet_key}"

    def s3_uri_for(self, dataset: str) -> str:
        filename = self.DATASET_FILES.get(dataset, self.DATASET_FILES["active"])
        return f"s3://{self.s3_bucket}/leads/{filename}"

    def get_dataset_filename(self, dataset: str) -> str:
        return self.DATASET_FILES.get(dataset, self.DATASET_FILES["active"])


settings = Settings()
