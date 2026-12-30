"""Provider-neutral LLM configuration: generic llm_* fields and nvidia_* back-compat."""

import os
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.config import MIN_SENSITIVE_VALUE_LENGTH, Settings
from app.shadow.redaction import MIN_CONFIGURED_SECRET_LENGTH

ENV_EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"


def make_settings(**overrides: Any) -> Settings:
    """Build Settings ignoring any local .env so tests stay hermetic."""
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def test_legacy_nvidia_key_backfills_generic_field():
    # An existing E2E_HEALER_NVIDIA_API_KEY-only setup must keep working: the legacy key
    # is folded into the generic llm_api_key, along with the nvidia base_url/model defaults.
    settings = make_settings(nvidia_api_key="nvapi-legacy")
    assert settings.llm_api_key == "nvapi-legacy"
    assert settings.llm_base_url == "https://integrate.api.nvidia.com/v1"
    assert settings.llm_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"


def test_explicit_generic_field_overrides_legacy():
    settings = make_settings(nvidia_api_key="nvapi-legacy", llm_api_key="explicit")
    assert settings.llm_api_key == "explicit"


def test_legacy_max_tokens_only_maps_when_set():
    assert make_settings(nvidia_max_tokens=8192).llm_max_tokens == 8192


def test_non_nvidia_provider_ignores_legacy_fields():
    # A different provider must not inherit NVIDIA's key/base_url/model.
    settings = make_settings(
        llm_provider="openai",
        nvidia_api_key="nvapi-legacy",
        llm_api_key="sk-openai",
        llm_model="gpt-4o-mini",
    )
    assert settings.llm_api_key == "sk-openai"
    assert settings.llm_base_url == ""
    assert settings.llm_model == "gpt-4o-mini"


@pytest.mark.parametrize(
    "provider",
    [
        "nvidia",
        "openai",
        "anthropic",
        "ollama",
        "deepseek",
        "orcarouter",
        "nodecode",
        "hopscotch",
        "trustedrouter",
    ],
)
def test_known_providers_are_accepted(provider):
    assert make_settings(llm_provider=provider, llm_model="test-model").llm_provider == provider


def test_unknown_provider_is_rejected():
    with pytest.raises(ValidationError):
        make_settings(llm_provider="foobar")


def test_jsx_chunk_margin_lines_rejects_negative_values():
    with pytest.raises(ValidationError):
        make_settings(jsx_chunk_margin_lines=-1)


# --- repair-loop and token-limit bounds -------------------------------------------


@pytest.mark.parametrize("bad", [0, -1, -5])
def test_max_loops_rejects_zero_and_negative(bad):
    with pytest.raises(ValidationError, match="max_loops"):
        make_settings(max_loops=bad)


@pytest.mark.parametrize("bad", [4, 10, 100])
def test_max_loops_rejects_values_above_three(bad):
    with pytest.raises(ValidationError, match="max_loops"):
        make_settings(max_loops=bad)


@pytest.mark.parametrize("good", [1, 2, 3])
def test_max_loops_accepts_one_through_three(good):
    assert make_settings(max_loops=good).max_loops == good


@pytest.mark.parametrize("field", ["llm_max_tokens", "nvidia_max_tokens"])
@pytest.mark.parametrize("bad", [0, -1, -100])
def test_token_limits_reject_zero_and_negative(field, bad):
    with pytest.raises(ValidationError, match=field):
        make_settings(**{field: bad})


@pytest.mark.parametrize("field", ["llm_max_tokens", "nvidia_max_tokens"])
def test_token_limits_accept_positive_values(field):
    assert make_settings(**{field: 512}).model_dump()[field] == 512


@pytest.mark.parametrize("bad", [0, -1, -0.5])
def test_the_request_timeout_rejects_zero_and_negative(bad):
    # Zero or less would make every call fail at once, or mean no timeout at all.
    with pytest.raises(ValidationError, match="llm_timeout_seconds"):
        make_settings(llm_timeout_seconds=bad)


def test_the_request_timeout_accepts_fractions_of_a_second():
    assert make_settings(llm_timeout_seconds=0.5).llm_timeout_seconds == 0.5


# --- fail-fast model requirement --------------------------------------------------


@pytest.mark.parametrize("provider", ["openai", "anthropic", "ollama", "deepseek", "orcarouter"])
def test_provider_without_model_is_rejected(provider):
    # NVIDIA is excluded: its legacy nvidia_model default is backfilled, so no explicit
    # model is required there (see test_nvidia_provider_gets_legacy_default_model).
    with pytest.raises(ValidationError, match="llm_model"):
        make_settings(llm_provider=provider)


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_blank_model_without_provider_default_is_rejected(blank):
    with pytest.raises(ValidationError, match="llm_model"):
        make_settings(llm_provider="openai", llm_model=blank)


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_generic_values_fall_back_to_nvidia_defaults(blank):
    # Empty lines copied from .env.example must not hide the NVIDIA key, endpoint or model.
    settings = make_settings(
        llm_api_key=blank, llm_base_url=blank, llm_model=blank, nvidia_api_key="nvapi-legacy"
    )
    assert settings.llm_api_key == "nvapi-legacy"
    assert settings.llm_base_url == settings.nvidia_base_url
    assert settings.llm_model == settings.nvidia_model


@pytest.mark.parametrize("provider", ["openai", "anthropic", "deepseek", "ollama"])
def test_whitespace_key_and_base_url_count_as_unset_without_a_provider_default(provider):
    # app.llm falls back to OPENAI_API_KEY and friends only when llm_api_key is falsy, so a
    # whitespace value left in place would be sent as the key.
    settings = make_settings(
        llm_provider=provider, llm_api_key="   ", llm_base_url=" \t", llm_model="some-model"
    )
    assert settings.llm_api_key == ""
    assert settings.llm_base_url == ""


def test_copied_env_example_loads_with_default_provider(monkeypatch):
    for name in list(os.environ):
        if name.startswith("E2E_HEALER_"):
            monkeypatch.delenv(name)
    settings = Settings(_env_file=ENV_EXAMPLE)  # type: ignore[call-arg]
    assert settings.llm_provider == "nvidia"
    assert settings.llm_model == settings.nvidia_model
    # No placeholder key may stand in for a real one: an unedited copy must report a missing
    # key, not send "nvapi-..." to the provider.
    assert settings.llm_api_key == ""


def test_nvidia_provider_gets_legacy_default_model():
    # NVIDIA is the one provider with a back-compat default, so no explicit model is needed.
    assert make_settings().llm_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"


def test_orcarouter_specific_settings_map_to_generic_fields():
    settings = make_settings(
        llm_provider="orcarouter",
        llm_model="router-model",
        orcarouter_api_key="router-key",
    )

    assert settings.llm_api_key == "router-key"
    assert settings.llm_base_url == "https://api.orcarouter.ai/v1"


def test_orcarouter_generic_settings_override_specific_fields():
    settings = make_settings(
        llm_provider="orcarouter",
        llm_api_key="generic-key",
        llm_base_url="https://proxy.example.com/v1",
        llm_model="router-model",
        orcarouter_api_key="router-key",
        orcarouter_base_url="https://ignored.example.com/v1",
    )

    assert settings.llm_api_key == "generic-key"
    assert settings.llm_base_url == "https://proxy.example.com/v1"


def test_orcarouter_standard_environment_variables_are_supported(monkeypatch):
    monkeypatch.setenv("ORCAROUTER_API_KEY", "router-key")
    monkeypatch.setenv("ORCAROUTER_BASE_URL", "https://router.example.com/v1")

    settings = make_settings(llm_provider="orcarouter", llm_model="router-model")

    assert settings.llm_api_key == "router-key"
    assert settings.llm_base_url == "https://router.example.com/v1"


def test_nodecode_specific_settings_map_to_generic_fields():
    settings = make_settings(
        llm_provider="nodecode",
        nodecode_api_key="sk-nc-test-key",
    )

    assert settings.llm_api_key == "sk-nc-test-key"
    assert settings.llm_base_url == "https://api.nodecode.ai/v1"
    assert settings.llm_model == "nodecode-cyber-v1"


def test_nodecode_generic_settings_override_specific_fields():
    settings = make_settings(
        llm_provider="nodecode",
        llm_api_key="generic-key",
        llm_base_url="https://proxy.example.com/v1",
        llm_model="custom-model",
        nodecode_api_key="sk-nc-ignored",
        nodecode_base_url="https://ignored.example.com/v1",
        nodecode_model="ignored-model",
    )

    assert settings.llm_api_key == "generic-key"
    assert settings.llm_base_url == "https://proxy.example.com/v1"
    assert settings.llm_model == "custom-model"


def test_nodecode_standard_environment_variables_are_supported(monkeypatch):
    monkeypatch.setenv("NODECODE_API_KEY", "sk-nc-env-key")
    monkeypatch.setenv("NODECODE_BASE_URL", "https://nodecode.example.com/v1")
    monkeypatch.setenv("NODECODE_MODEL", "nodecode-cyber-v1")

    settings = make_settings(llm_provider="nodecode")

    assert settings.llm_api_key == "sk-nc-env-key"
    assert settings.llm_base_url == "https://nodecode.example.com/v1"
    assert settings.llm_model == "nodecode-cyber-v1"


def test_nodecode_blank_model_falls_back_to_default():
    settings = make_settings(llm_provider="nodecode", llm_model="   ")
    assert settings.llm_model == settings.nodecode_model


GENERIC_LLM_ENV = ("E2E_HEALER_LLM_API_KEY", "E2E_HEALER_LLM_BASE_URL", "E2E_HEALER_LLM_MODEL")
HOPSCOTCH_ENV = (
    "HOPSCOTCH_API_KEY",
    "HOPSCOTCH_BASE_URL",
    "HOPSCOTCH_MODEL",
    "E2E_HEALER_HOPSCOTCH_API_KEY",
    "E2E_HEALER_HOPSCOTCH_BASE_URL",
    "E2E_HEALER_HOPSCOTCH_MODEL",
)
TRUSTEDROUTER_ENV = (
    "TRUSTEDROUTER_API_KEY",
    "TRUSTEDROUTER_BASE_URL",
    "TRUSTEDROUTER_MODEL",
    "E2E_HEALER_TRUSTEDROUTER_API_KEY",
    "E2E_HEALER_TRUSTEDROUTER_BASE_URL",
    "E2E_HEALER_TRUSTEDROUTER_MODEL",
)


def clear_env(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Drop exported variables so a developer's shell cannot change the result."""
    for name in names:
        monkeypatch.delenv(name, raising=False)


def test_hopscotch_specific_settings_map_to_generic_fields(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV, *HOPSCOTCH_ENV)
    settings = make_settings(
        llm_provider="hopscotch",
        hopscotch_api_key="hopscotch-test-key",
    )

    assert settings.llm_api_key == "hopscotch-test-key"
    assert settings.llm_base_url == "https://api.hopscotchlabs.ai/v1"
    assert settings.llm_model == "z-ai/glm-5.3"


def test_hopscotch_generic_settings_override_specific_fields(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV, *HOPSCOTCH_ENV)
    settings = make_settings(
        llm_provider="hopscotch",
        llm_api_key="generic-key",
        llm_base_url="https://proxy.example.com/v1",
        llm_model="custom-model",
        hopscotch_api_key="hopscotch-ignored",
        hopscotch_base_url="https://ignored.example.com/v1",
        hopscotch_model="ignored-model",
    )

    assert settings.llm_api_key == "generic-key"
    assert settings.llm_base_url == "https://proxy.example.com/v1"
    assert settings.llm_model == "custom-model"


def test_hopscotch_blank_generic_key_and_base_url_fall_back_to_dedicated_values(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV, *HOPSCOTCH_ENV)
    monkeypatch.setenv("E2E_HEALER_LLM_API_KEY", "")
    monkeypatch.setenv("E2E_HEALER_LLM_BASE_URL", "")
    monkeypatch.setenv("HOPSCOTCH_API_KEY", "hopscotch-env-key")
    monkeypatch.setenv("HOPSCOTCH_BASE_URL", "https://hopscotch.example.com/v1")

    settings = make_settings(llm_provider="hopscotch")

    assert settings.llm_api_key == "hopscotch-env-key"
    assert settings.llm_base_url == "https://hopscotch.example.com/v1"


def test_hopscotch_standard_environment_variables_are_supported(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV)
    monkeypatch.setenv("HOPSCOTCH_API_KEY", "hopscotch-env-key")
    monkeypatch.setenv("HOPSCOTCH_BASE_URL", "https://hopscotch.example.com/v1")
    monkeypatch.setenv("HOPSCOTCH_MODEL", "google-aistudio/gemini-4-neon")

    settings = make_settings(llm_provider="hopscotch")

    assert settings.llm_api_key == "hopscotch-env-key"
    assert settings.llm_base_url == "https://hopscotch.example.com/v1"
    assert settings.llm_model == "google-aistudio/gemini-4-neon"


def test_hopscotch_blank_model_falls_back_to_default():
    settings = make_settings(llm_provider="hopscotch", llm_model="   ")
    assert settings.llm_model == settings.hopscotch_model


def test_trustedrouter_specific_settings_map_to_generic_fields(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV, *TRUSTEDROUTER_ENV)
    settings = make_settings(
        llm_provider="trustedrouter",
        trustedrouter_api_key="trustedrouter-test-key",
    )

    assert settings.llm_api_key == "trustedrouter-test-key"
    assert settings.llm_base_url == "https://api.trustedrouter.com/v1"
    assert settings.llm_model == "deepseek/deepseek-v4-flash"


def test_trustedrouter_generic_settings_override_specific_fields(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV, *TRUSTEDROUTER_ENV)
    settings = make_settings(
        llm_provider="trustedrouter",
        llm_api_key="generic-key",
        llm_base_url="https://proxy.example.com/v1",
        llm_model="custom-model",
        trustedrouter_api_key="trustedrouter-ignored",
        trustedrouter_base_url="https://ignored.example.com/v1",
        trustedrouter_model="ignored-model",
    )

    assert settings.llm_api_key == "generic-key"
    assert settings.llm_base_url == "https://proxy.example.com/v1"
    assert settings.llm_model == "custom-model"


def test_trustedrouter_blank_generic_key_and_base_url_fall_back_to_dedicated_values(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV, *TRUSTEDROUTER_ENV)
    monkeypatch.setenv("E2E_HEALER_LLM_API_KEY", "")
    monkeypatch.setenv("E2E_HEALER_LLM_BASE_URL", "")
    monkeypatch.setenv("TRUSTEDROUTER_API_KEY", "trustedrouter-env-key")
    monkeypatch.setenv("TRUSTEDROUTER_BASE_URL", "https://trustedrouter.example.com/v1")

    settings = make_settings(llm_provider="trustedrouter")

    assert settings.llm_api_key == "trustedrouter-env-key"
    assert settings.llm_base_url == "https://trustedrouter.example.com/v1"


def test_trustedrouter_standard_environment_variables_are_supported(monkeypatch):
    clear_env(monkeypatch, *GENERIC_LLM_ENV)
    monkeypatch.setenv("TRUSTEDROUTER_API_KEY", "trustedrouter-env-key")
    monkeypatch.setenv("TRUSTEDROUTER_BASE_URL", "https://trustedrouter.example.com/v1")
    monkeypatch.setenv("TRUSTEDROUTER_MODEL", "google/gemini-4-neon")

    settings = make_settings(llm_provider="trustedrouter")

    assert settings.llm_api_key == "trustedrouter-env-key"
    assert settings.llm_base_url == "https://trustedrouter.example.com/v1"
    assert settings.llm_model == "google/gemini-4-neon"


def test_trustedrouter_blank_model_falls_back_to_default():
    settings = make_settings(llm_provider="trustedrouter", llm_model="   ")
    assert settings.llm_model == settings.trustedrouter_model


# --- redaction boundary configuration (#377) ----------------------------------------------


def test_the_configuration_floor_matches_the_redaction_constant() -> None:
    # Duplicated so config validation need not import the redaction module; keep them equal.
    assert MIN_SENSITIVE_VALUE_LENGTH == MIN_CONFIGURED_SECRET_LENGTH


def test_sensitive_env_vars_accepts_a_comma_separated_list_of_names() -> None:
    settings = make_settings(sensitive_env_vars="GITHUB_TOKEN, NPM_TOKEN")
    assert settings.sensitive_env_vars == "GITHUB_TOKEN, NPM_TOKEN"


@pytest.mark.parametrize("bad", ["GITHUB-TOKEN", "1TOKEN", "TOKEN KEY", "TOKEN=1"])
def test_sensitive_env_vars_rejects_names_that_cannot_name_a_variable(bad) -> None:
    # A mistyped name redacts nothing while looking configured, so fail at load.
    with pytest.raises(ValidationError, match="sensitive_env_vars"):
        make_settings(sensitive_env_vars=f"NPM_TOKEN,{bad}")


@pytest.mark.parametrize("bad", ["abc", "a", "abcdef,xyz"])
def test_sensitive_values_rejects_literals_shorter_than_four_characters(bad) -> None:
    with pytest.raises(ValidationError, match="sensitive_values"):
        make_settings(sensitive_values=bad)


def test_sensitive_values_accepts_a_literal_at_the_minimum_length() -> None:
    settings = make_settings(sensitive_values="abcd")
    assert settings.sensitive_values.get_secret_value() == "abcd"


def test_blank_sensitive_entries_are_allowed() -> None:
    # Trailing commas and padding are common in .env files; neither is a misconfiguration.
    settings = make_settings(sensitive_env_vars=" , ", sensitive_values=" , ")
    assert settings.sensitive_env_vars == " , "


def test_a_sensitive_literal_is_masked_in_repr_and_model_dump() -> None:
    # --json writes a model dump and logs render repr; neither may quote these values.
    settings = make_settings(sensitive_values="tenant-secret-value")
    assert "tenant-secret-value" not in repr(settings)
    assert "tenant-secret-value" not in str(settings.model_dump())
