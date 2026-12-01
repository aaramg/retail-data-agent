"""`.env.example` is the setup documentation for reviewers, so it must list every setting the application reads."""

from pathlib import Path

from retail_agent.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"


def documented_variables() -> set[str]:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    return {line.partition("=")[0].strip() for line in lines if "=" in line and not line.lstrip().startswith("#")}


def setting_variable(name: str) -> str:
    alias = Settings.model_fields[name].validation_alias
    return alias if isinstance(alias, str) else f"{Settings.model_config.get('env_prefix', '')}{name}".upper()


def test_env_example_documents_every_setting() -> None:
    expected = {setting_variable(name) for name in Settings.model_fields}

    assert expected <= documented_variables()


def test_env_example_contains_no_secret_values() -> None:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()

    assert "GOOGLE_API_KEY=" in lines
    assert "GOOGLE_CLOUD_PROJECT=" in lines
