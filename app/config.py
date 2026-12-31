"""Type-safe configuration via Pydantic Settings."""

from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal[
    "nvidia",
    "openai",
    "anthropic",
    "ollama",
    "deepseek",
    "orcarouter",
    "nodecode",
    "hopscotch",
    "trustedrouter",
]
# Mirrors app.shadow.redaction.MIN_CONFIGURED_SECRET_LENGTH; duplicated so configuration
# validation does not import the redaction module (which imports these settings).
MIN_SENSITIVE_VALUE_LENGTH = 4
# Generic settings a provider's own values back-fill. A blank one (an empty line copied from
# .env.example) counts as unset, so it never hides the provider's default.
_GENERIC_LLM_TEXT_FIELDS = frozenset({"llm_api_key", "llm_base_url", "llm_model"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="E2E_HEALER_", env_file=".env", extra="ignore", populate_by_name=True
    )

    # Provider-neutral LLM configuration: `llm_provider` selects the backend, and the generic
    # `llm_*` fields are what every provider client reads. The legacy `nvidia_*` fields below
    # are mapped onto the generic ones when provider=nvidia.
    llm_provider: LLMProvider = Field(
        default="nvidia",
        description=(
            "LLM backend: nvidia | openai | anthropic | ollama | deepseek | orcarouter | nodecode"
            " | hopscotch | trustedrouter"
        ),
    )
    llm_api_key: str = Field(default="", description="API key for the selected provider")
    llm_base_url: str = Field(
        default="", description="OpenAI-compatible endpoint (empty = provider SDK default)"
    )
    llm_model: str = Field(default="", description="Structured-Outputs-capable model")
    llm_max_tokens: int = Field(
        default=4096,
        ge=1,
        description="completion token cap (reasoning models need headroom); must be >= 1",
    )
    llm_timeout_seconds: float = Field(
        default=120.0,
        gt=0,
        description=(
            "seconds before one provider request gives up; without it a provider that never "
            "answers hangs the run (#471). Raise it for slow local models; must be > 0"
        ),
    )
    llm_requests_per_minute: int = Field(
        default=0,
        ge=0,
        description=(
            "most model calls to start per minute, across every process using the same key and "
            "endpoint (all --jobs workers); 0 = no limit. Set it to a free tier's per-minute "
            "limit to avoid 429s instead of recovering from them (#456)"
        ),
    )

    # Legacy NVIDIA-specific fields, folded into the generic llm_* fields when
    # llm_provider is "nvidia".
    nvidia_api_key: str = Field(default="", description="NVIDIA NIM API key (legacy)")
    nvidia_base_url: str = Field(
        default="https://integrate.api.nvidia.com/v1",
        description="NVIDIA OpenAI-compatible endpoint (legacy)",
    )
    nvidia_model: str = Field(
        default="nvidia/nemotron-3.5-super-vl-120b-a12b",
        description="Structured-Outputs-capable model (legacy)",
    )
    nvidia_max_tokens: int = Field(
        default=4096, ge=1, description="completion token cap (legacy); must be >= 1"
    )
    # OrcaRouter's own standard variable names, mapped onto the generic settings only when it
    # is selected.
    orcarouter_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("ORCAROUTER_API_KEY", "E2E_HEALER_ORCAROUTER_API_KEY"),
        description="OrcaRouter API key (used only when llm_provider=orcarouter)",
    )
    orcarouter_base_url: str = Field(
        default="https://api.orcarouter.ai/v1",
        validation_alias=AliasChoices("ORCAROUTER_BASE_URL", "E2E_HEALER_ORCAROUTER_BASE_URL"),
        description="OrcaRouter OpenAI-compatible endpoint",
    )
    # Nodecode's own standard variable names, mapped onto the generic settings only when it
    # is selected.
    nodecode_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("NODECODE_API_KEY", "E2E_HEALER_NODECODE_API_KEY"),
        description="Nodecode API key (used only when llm_provider=nodecode)",
    )
    nodecode_base_url: str = Field(
        default="https://api.nodecode.ai/v1",
        validation_alias=AliasChoices("NODECODE_BASE_URL", "E2E_HEALER_NODECODE_BASE_URL"),
        description="Nodecode OpenAI-compatible endpoint",
    )
    nodecode_model: str = Field(
        default="nodecode-cyber-v1",
        validation_alias=AliasChoices("NODECODE_MODEL", "E2E_HEALER_NODECODE_MODEL"),
        description="Nodecode Cyber v1 model (used only when llm_provider=nodecode)",
    )
    # Hopscotch's own standard variable names, mapped onto the generic settings only when it
    # is selected.
    hopscotch_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("HOPSCOTCH_API_KEY", "E2E_HEALER_HOPSCOTCH_API_KEY"),
        description="Hopscotch API key (used only when llm_provider=hopscotch)",
    )
    hopscotch_base_url: str = Field(
        default="https://api.hopscotchlabs.ai/v1",
        validation_alias=AliasChoices("HOPSCOTCH_BASE_URL", "E2E_HEALER_HOPSCOTCH_BASE_URL"),
        description="Hopscotch OpenAI-compatible endpoint",
    )
    hopscotch_model: str = Field(
        default="z-ai/glm-5.3",
        validation_alias=AliasChoices("HOPSCOTCH_MODEL", "E2E_HEALER_HOPSCOTCH_MODEL"),
        description="Hopscotch provider/model id (used only when llm_provider=hopscotch)",
    )
    # TrustedRouter's own standard variable names, mapped onto the generic settings only when it
    # is selected.
    trustedrouter_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("TRUSTEDROUTER_API_KEY", "E2E_HEALER_TRUSTEDROUTER_API_KEY"),
        description="TrustedRouter API key (used only when llm_provider=trustedrouter)",
    )
    trustedrouter_base_url: str = Field(
        default="https://api.trustedrouter.com/v1",
        validation_alias=AliasChoices(
            "TRUSTEDROUTER_BASE_URL", "E2E_HEALER_TRUSTEDROUTER_BASE_URL"
        ),
        description="TrustedRouter OpenAI-compatible endpoint",
    )
    trustedrouter_model: str = Field(
        default="deepseek/deepseek-v4-flash",
        validation_alias=AliasChoices("TRUSTEDROUTER_MODEL", "E2E_HEALER_TRUSTEDROUTER_MODEL"),
        description="TrustedRouter provider/model id (used only when llm_provider=trustedrouter)",
    )
    # Redaction boundary: these values are replaced in prompts, structured logs, and the evidence
    # bundle, on top of the built-in credential patterns. Environment variables are resolved by
    # name at redaction time so their values never live in a settings object.
    sensitive_env_vars: str = Field(
        default="",
        description="comma-separated environment variable names whose values must be redacted",
    )
    sensitive_values: SecretStr = Field(
        default=SecretStr(""),
        description="comma-separated literal values to redact (masked in repr)",
    )
    max_loops: int = Field(
        default=3,
        ge=1,
        le=3,
        description="repair loop cap (Router termination); Commandment #3 keeps this in 1..3",
    )
    playwright_cmd: str = Field(default="npx playwright test", description="Playwright invocation")
    test_timeout_seconds: int = Field(
        default=120,
        gt=0,
        description="max seconds a Playwright test run may take before it is killed and "
        "treated as a failure (prevents a hung run from blocking the repair loop)",
    )
    verify_selectors: bool = Field(
        default=True, description="verify patched selectors against the live DOM before re-running"
    )
    app_url: str = Field(
        default="", description="URL the Selector Verifier loads to check candidate selectors"
    )
    node_cmd: str = Field(
        default="node", description="Node.js executable for the selector verifier"
    )
    test_results_dir: str = Field(
        default="test-results",
        description="Playwright output dir holding error-context.md failure snapshots",
    )
    jsx_chunk_margin_lines: int = Field(
        default=1,
        ge=0,
        description="extra context lines around the enclosing JSX element chunk",
    )
    sandbox_mode: str = Field(
        default="relaxed",
        description="sandbox mode: strict, relaxed, or off",
    )
    workspace_root: str = Field(
        default=".",
        description="root directory for strict sandbox path checks",
    )
    write_globs: str = Field(
        default="*.spec.js,*.spec.jsx,*.spec.ts,*.spec.tsx,"
        "*.test.js,*.test.jsx,*.test.ts,*.test.tsx,"
        "**/*.spec.js,**/*.spec.jsx,**/*.spec.ts,**/*.spec.tsx,"
        "**/*.test.js,**/*.test.jsx,**/*.test.ts,**/*.test.tsx",
        description="comma-separated writable test-file globs",
    )
    deny_globs: str = Field(
        default=".env,.env.*,**/.env,**/.env.*,.git/**,.github/**,"
        "node_modules/**,.venv/**,uv.lock,package-lock.json,pnpm-lock.yaml,yarn.lock",
        description="comma-separated path globs denied by the sandbox",
    )
    architecture_allow_globs: str = Field(
        default="**/*", description="path globs allowed for generated patches"
    )
    architecture_deny_globs: str = Field(
        default="", description="path globs forbidden for generated patches"
    )
    allow_temp_helper: bool = Field(
        default=True,
        description="allow the temporary selector verifier helper file",
    )
    slack_webhook_url: str = Field(
        default="",
        description="Slack incoming webhook URL for heal notifications (no-op when empty)",
    )
    log_level: str = Field(default="INFO")

    @model_validator(mode="after")
    def _map_provider_specific_fields(self) -> "Settings":
        """Fold provider-specific values into generic LLM settings when selected.

        Only fields the user did not set explicitly are back-filled, so an explicit llm_*
        override always wins over the provider default. A blank generic value counts as unset:
        it is cleared here, so neither this back-fill nor a later truthiness check (a key's
        environment-variable fallback, for one) mistakes whitespace for a configured value.
        """
        for name in _GENERIC_LLM_TEXT_FIELDS:
            if not getattr(self, name).strip():
                setattr(self, name, "")
        explicit = {
            name
            for name in self.model_fields_set
            if name not in _GENERIC_LLM_TEXT_FIELDS or getattr(self, name)
        }
        if self.llm_provider == "nvidia":
            if "llm_api_key" not in explicit and self.nvidia_api_key:
                self.llm_api_key = self.nvidia_api_key
            if "llm_base_url" not in explicit:
                self.llm_base_url = self.nvidia_base_url
            if "llm_model" not in explicit:
                self.llm_model = self.nvidia_model
            if "llm_max_tokens" not in explicit and "nvidia_max_tokens" in explicit:
                self.llm_max_tokens = self.nvidia_max_tokens
        elif self.llm_provider == "orcarouter":
            if "llm_api_key" not in explicit and self.orcarouter_api_key:
                self.llm_api_key = self.orcarouter_api_key
            if "llm_base_url" not in explicit:
                self.llm_base_url = self.orcarouter_base_url
        elif self.llm_provider == "nodecode":
            if "llm_api_key" not in explicit and self.nodecode_api_key:
                self.llm_api_key = self.nodecode_api_key
            if "llm_base_url" not in explicit:
                self.llm_base_url = self.nodecode_base_url
            if "llm_model" not in explicit:
                self.llm_model = self.nodecode_model
        elif self.llm_provider == "hopscotch":
            if "llm_api_key" not in explicit and self.hopscotch_api_key:
                self.llm_api_key = self.hopscotch_api_key
            if "llm_base_url" not in explicit:
                self.llm_base_url = self.hopscotch_base_url
            if "llm_model" not in explicit:
                self.llm_model = self.hopscotch_model
        elif self.llm_provider == "trustedrouter":
            if "llm_api_key" not in explicit and self.trustedrouter_api_key:
                self.llm_api_key = self.trustedrouter_api_key
            if "llm_base_url" not in explicit:
                self.llm_base_url = self.trustedrouter_base_url
            if "llm_model" not in explicit:
                self.llm_model = self.trustedrouter_model
        return self

    @model_validator(mode="after")
    def _validate_sensitive_values(self) -> "Settings":
        """Reject sensitive-value configuration that would silently redact nothing.

        A mistyped variable name and a two-character literal both look like working
        configuration but replace nothing, so fail at load rather than ship evidence the user
        believes is redacted.
        """
        for name in self.sensitive_env_vars.split(","):
            variable = name.strip()
            if variable and not variable.isidentifier():
                raise ValueError(
                    f"sensitive_env_vars entry {variable!r} is not a valid environment "
                    "variable name (set E2E_HEALER_SENSITIVE_ENV_VARS)"
                )
        for value in self.sensitive_values.get_secret_value().split(","):
            literal = value.strip()
            if literal and len(literal) < MIN_SENSITIVE_VALUE_LENGTH:
                raise ValueError(
                    "sensitive_values entries must be at least "
                    f"{MIN_SENSITIVE_VALUE_LENGTH} characters long "
                    "(set E2E_HEALER_SENSITIVE_VALUES)"
                )
        return self

    @model_validator(mode="after")
    def _require_model_for_provider(self) -> "Settings":
        """Fail fast when a provider is selected without a model name.

        Runs after provider-specific settings are mapped, so the NVIDIA back-compat default
        satisfies the check. An empty model otherwise surfaces deep inside the provider SDK on
        the first LLM call.
        """
        if not self.llm_model.strip():
            raise ValueError(
                f"llm_model must be set for provider '{self.llm_provider}' "
                "(set E2E_HEALER_LLM_MODEL in .env)"
            )
        return self


settings = Settings()
