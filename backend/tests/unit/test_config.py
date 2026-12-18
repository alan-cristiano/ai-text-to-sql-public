import pytest

from app.config import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_LANGFUSE_BASE_URL,
    ConfigError,
    Settings,
    load_settings,
)

VALID_ENV = {
    "DATABASE_URL": "postgresql://app_owner:x@localhost:5432/text_to_sql",
    "READONLY_DATABASE_URL": "postgresql://readonly_user:x@localhost:5432/text_to_sql",
}


def test_loads_required_variables() -> None:
    settings = load_settings(VALID_ENV)

    assert settings == Settings(
        database_url=VALID_ENV["DATABASE_URL"],
        readonly_database_url=VALID_ENV["READONLY_DATABASE_URL"],
    )


def test_missing_variables_are_all_listed_in_the_error() -> None:
    with pytest.raises(ConfigError) as error:
        load_settings({})

    message = str(error.value)
    assert "DATABASE_URL" in message
    assert "READONLY_DATABASE_URL" in message
    assert ".env.example" in message


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_variable_counts_as_missing(blank: str) -> None:
    env = {**VALID_ENV, "DATABASE_URL": blank}

    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_settings(env)


def test_gemini_variables_are_optional_with_default_model() -> None:
    settings = load_settings(VALID_ENV)

    assert settings.gemini_api_key == ""
    assert settings.gemini_model == DEFAULT_GEMINI_MODEL


def test_reads_gemini_variables() -> None:
    env = {**VALID_ENV, "GEMINI_API_KEY": "chave", "GEMINI_MODEL": "outro-modelo"}

    settings = load_settings(env)

    assert settings.gemini_api_key == "chave"
    assert settings.gemini_model == "outro-modelo"


def test_blank_gemini_model_uses_default() -> None:
    settings = load_settings({**VALID_ENV, "GEMINI_MODEL": "  "})

    assert settings.gemini_model == DEFAULT_GEMINI_MODEL


def test_reads_process_environment_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in VALID_ENV.items():
        monkeypatch.setenv(name, value)

    assert load_settings().database_url == VALID_ENV["DATABASE_URL"]


def test_langfuse_is_disabled_by_default() -> None:
    settings = load_settings(VALID_ENV)

    assert settings.langfuse_enabled is False


@pytest.mark.parametrize("value", ["true", "TRUE", " True "])
def test_reads_langfuse_variables_when_enabled(value: str) -> None:
    env = {
        **VALID_ENV,
        "LANGFUSE_ENABLED": value,
        "LANGFUSE_PUBLIC_KEY": "pk-lf-x",
        "LANGFUSE_SECRET_KEY": "sk-lf-x",
        "LANGFUSE_BASE_URL": "https://us.cloud.langfuse.com",
    }

    settings = load_settings(env)

    assert settings.langfuse_enabled is True
    assert settings.langfuse_public_key == "pk-lf-x"
    assert settings.langfuse_secret_key == "sk-lf-x"
    assert settings.langfuse_base_url == "https://us.cloud.langfuse.com"


@pytest.mark.parametrize("value", ["", "false", "FALSE"])
def test_false_or_blank_disables_langfuse(value: str) -> None:
    settings = load_settings({**VALID_ENV, "LANGFUSE_ENABLED": value})

    assert settings.langfuse_enabled is False


def test_invalid_langfuse_enabled_is_an_error() -> None:
    with pytest.raises(ConfigError, match="LANGFUSE_ENABLED"):
        load_settings({**VALID_ENV, "LANGFUSE_ENABLED": "sim"})


def test_enabled_langfuse_requires_both_keys() -> None:
    env = {**VALID_ENV, "LANGFUSE_ENABLED": "true", "LANGFUSE_PUBLIC_KEY": "pk-lf-x"}

    with pytest.raises(ConfigError, match="LANGFUSE_SECRET_KEY"):
        load_settings(env)


def test_langfuse_base_url_defaults_to_cloud() -> None:
    settings = load_settings(VALID_ENV)

    assert settings.langfuse_base_url == DEFAULT_LANGFUSE_BASE_URL
