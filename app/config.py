# app/config.py

from pathlib import Path
from pydantic import FilePath
from pydantic_settings import BaseSettings, SettingsConfigDict

env_path = Path(__file__).resolve().parent.parent / '.env'

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=env_path, env_file_encoding="utf-8")

    jwt_secret: str
    anthropic_api_key: str

    # RDS, IAM database authentication.
    # No defaults for region, host, or CA bundle: missing config fails at startup.
    aws_region: str
    db_host: str                # real RDS endpoint hostname: signed into the token and checked against the cert
    db_port: int = 5432         # real RDS port: signed into the token
    db_name: str = "postgres"   # bootstrap.sql creates the tables in this database
    db_ca_bundle: FilePath      # AWS RDS global CA bundle; must exist on disk

    # Workstation / SSM tunnel only (Session A). Leave unset in ECS.
    db_hostaddr: str | None = None      # e.g. 127.0.0.1: where TCP goes; cert is still checked against db_host
    db_connect_port: int | None = None  # e.g. 15432: local tunnel port; token still signed for db_port
    
    # S3 documents bucket. Required everywhere; in ECS, set DOCS_BUCKET from
    # aws_s3_bucket.internal_docs.id (Layer 6 task definition).
    docs_bucket: str

settings = Settings()