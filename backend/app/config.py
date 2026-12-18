import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache

REQUIRED_VARIABLES = ("DATABASE_URL", "READONLY_DATABASE_URL")
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_LANGFUSE_BASE_URL = "https://cloud.langfuse.com"


class ConfigError(Exception):
    """Configuração obrigatória ausente ou inválida."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    readonly_database_url: str
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    langfuse_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = DEFAULT_LANGFUSE_BASE_URL


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    source = os.environ if env is None else env
    missing = [name for name in REQUIRED_VARIABLES if not source.get(name, "").strip()]
    if missing:
        raise ConfigError(
            f"variáveis de ambiente obrigatórias ausentes: {', '.join(missing)} "
            "(copie .env.example para .env e preencha)"
        )
    langfuse_enabled = _parse_bool("LANGFUSE_ENABLED", source.get("LANGFUSE_ENABLED", ""))
    public_key = source.get("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = source.get("LANGFUSE_SECRET_KEY", "").strip()
    if langfuse_enabled:
        keys = {"LANGFUSE_PUBLIC_KEY": public_key, "LANGFUSE_SECRET_KEY": secret_key}
        missing_keys = [name for name, value in keys.items() if not value]
        if missing_keys:
            raise ConfigError(
                f"LANGFUSE_ENABLED=true exige {', '.join(missing_keys)} "
                "(ou use LANGFUSE_ENABLED=false)"
            )
    return Settings(
        database_url=source["DATABASE_URL"],
        readonly_database_url=source["READONLY_DATABASE_URL"],
        gemini_api_key=source.get("GEMINI_API_KEY", "").strip(),
        gemini_model=source.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL,
        langfuse_enabled=langfuse_enabled,
        langfuse_public_key=public_key,
        langfuse_secret_key=secret_key,
        langfuse_base_url=source.get("LANGFUSE_BASE_URL", "").strip() or DEFAULT_LANGFUSE_BASE_URL,
    )


def _parse_bool(name: str, raw: str) -> bool:
    value = raw.strip().lower()
    if value in ("", "false"):
        return False
    if value == "true":
        return True
    raise ConfigError(f"{name} deve ser true ou false (recebido: {raw!r})")


@lru_cache
def get_settings() -> Settings:
    return load_settings()
