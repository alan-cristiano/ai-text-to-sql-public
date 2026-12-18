import logging
from dataclasses import dataclass, field

import pytest

from app.prompts import (
    AGENT_PROMPT,
    CHART_PROMPT,
    EXPLANATION_PROMPT,
    LOCAL_PROMPTS,
    Prompt,
    RemotePrompt,
    load_prompts,
    publish_local_prompts,
)


@dataclass
class FakePromptSource:

    prompts: dict[str, RemotePrompt] | None = None
    error: Exception | None = None
    requested: list[str] = field(default_factory=list)

    def get_prompt(self, name: str) -> RemotePrompt | None:
        self.requested.append(name)
        if self.error is not None:
            raise self.error
        if self.prompts is None:
            return None
        return self.prompts[name]


def test_disabled_source_uses_local_texts() -> None:
    prompts = load_prompts(FakePromptSource())

    assert prompts == LOCAL_PROMPTS
    assert prompts.versions() == {
        AGENT_PROMPT: "local",
        CHART_PROMPT: "local",
        EXPLANATION_PROMPT: "local",
    }


def test_remote_prompts_are_used_with_their_versions() -> None:
    source = FakePromptSource(
        {
            AGENT_PROMPT: RemotePrompt("agente v3 {{schema}}", 3),
            CHART_PROMPT: RemotePrompt("gráfico v1", 1),
            EXPLANATION_PROMPT: RemotePrompt("explicação v2", 2),
        }
    )

    prompts = load_prompts(source)

    assert prompts.agent.text == "agente v3 {{schema}}"
    assert prompts.chart.text == "gráfico v1"
    assert prompts.explanation.text == "explicação v2"
    assert prompts.versions() == {AGENT_PROMPT: 3, CHART_PROMPT: 1, EXPLANATION_PROMPT: 2}


def test_network_failure_falls_back_to_local_with_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = FakePromptSource(error=ConnectionError("langfuse fora do ar"))

    with caplog.at_level(logging.WARNING, logger="app.prompts"):
        prompts = load_prompts(source)

    assert prompts == LOCAL_PROMPTS
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 3
    assert all("langfuse fora do ar" in record.getMessage() for record in warnings)
    assert AGENT_PROMPT in warnings[0].getMessage()


def test_failure_in_one_prompt_keeps_the_others_remote() -> None:
    @dataclass
    class PartialSource:
        def get_prompt(self, name: str) -> RemotePrompt | None:
            if name == CHART_PROMPT:
                raise TimeoutError("timeout")
            return RemotePrompt(f"{name} remoto", 5)

    prompts = load_prompts(PartialSource())

    assert prompts.versions() == {AGENT_PROMPT: 5, CHART_PROMPT: "local", EXPLANATION_PROMPT: 5}
    assert prompts.chart == LOCAL_PROMPTS.chart


def test_compile_fills_schema_variable() -> None:
    prompt = Prompt(AGENT_PROMPT, "Schema:\n{{schema}}\nFim.", version=None)

    assert prompt.compile(schema="orders(id int)") == "Schema:\norders(id int)\nFim."


def test_local_agent_prompt_uses_langfuse_variable_syntax() -> None:
    compiled = LOCAL_PROMPTS.agent.compile(schema="TABELA_X")

    assert "TABELA_X" in compiled
    assert "{{schema}}" not in compiled
    assert "{schema}" not in compiled


@dataclass
class FakePromptRegistry:

    published: dict[str, list[str]] = field(default_factory=dict)

    def get_prompt(self, name: str) -> RemotePrompt | None:
        if name not in self.published:
            raise LookupError(f"prompt {name!r} não encontrado")  
        versions = self.published[name]
        return RemotePrompt(versions[-1], len(versions))

    def create_prompt(self, name: str, text: str) -> int:
        self.published.setdefault(name, []).append(text)
        return len(self.published[name])


def test_publish_creates_missing_prompts_from_local_texts() -> None:
    registry = FakePromptRegistry()

    result = publish_local_prompts(registry)

    assert registry.published == {
        AGENT_PROMPT: [LOCAL_PROMPTS.agent.text],
        CHART_PROMPT: [LOCAL_PROMPTS.chart.text],
        EXPLANATION_PROMPT: [LOCAL_PROMPTS.explanation.text],
    }
    assert result == {
        AGENT_PROMPT: "publicado (versão 1)",
        CHART_PROMPT: "publicado (versão 1)",
        EXPLANATION_PROMPT: "publicado (versão 1)",
    }


def test_publish_skips_unchanged_and_versions_changed_prompts() -> None:
    registry = FakePromptRegistry(
        {
            AGENT_PROMPT: [LOCAL_PROMPTS.agent.text],
            CHART_PROMPT: ["texto antigo"],
            EXPLANATION_PROMPT: [LOCAL_PROMPTS.explanation.text],
        }
    )

    result = publish_local_prompts(registry)

    assert result == {
        AGENT_PROMPT: "sem mudança (versão 1)",
        CHART_PROMPT: "publicado (versão 2)",
        EXPLANATION_PROMPT: "sem mudança (versão 1)",
    }
    assert registry.published[CHART_PROMPT] == ["texto antigo", LOCAL_PROMPTS.chart.text]
