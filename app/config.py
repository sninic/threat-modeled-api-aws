from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

env_path = Path(__file__).resolve().parent.parent / '.env'

class Settings(BaseSettings):    
    model_config = SettingsConfigDict(env_file=env_path, env_file_encoding="utf-8")
    
    jwt_secret: str
    anthropic_api_key: str 
    
settings = Settings()