"""
Agent provider registry for multi-agent support.
Maps provider keys to their launch commands and display labels.
"""

import shlex
from pathlib import Path

PROVIDERS: dict[str, dict[str, str]] = {
    "claude-code": {
        "launch": "claude --continue || claude",
        "fresh": "claude",
        "label": "Claude Code",
        "instructions_flag": "--append-system-prompt-file",
    },
    "cursor": {"launch": "agent --continue || agent", "fresh": "agent", "label": "Cursor"},
    "opencode": {"launch": "opencode", "label": "OpenCode"},
    "gemini-cli": {"launch": "gemini", "label": "Gemini CLI"},
    "aider": {"launch": "aider", "label": "Aider"},
    "codex": {"launch": "codex", "label": "Codex CLI"},
    "pi": {"launch": "pi", "label": "Pi"},
}

DEFAULT_PROVIDER = "claude-code"


class InstructionsUnsupportedError(ValueError):
    """The agent has no way to start with extra system instructions."""


def resolve_provider(agent_provider: str | None, default_agent: str | None = None) -> str:
    provider = agent_provider or default_agent or DEFAULT_PROVIDER
    return provider if provider in PROVIDERS else DEFAULT_PROVIDER


def check_instructions_supported(provider: str) -> None:
    if not PROVIDERS[provider].get("instructions_flag"):
        raise InstructionsUnsupportedError(
            f"{PROVIDERS[provider]['label']} ({provider}) cannot start with extra system "
            "instructions; only claude-code can"
        )


def get_launch_command(
    agent_provider: str | None,
    default_agent: str | None = None,
    *,
    fresh: bool = False,
    system_prompt_file: Path | None = None,
) -> str:
    """Resolve the launch command for a given provider.

    ``fresh`` asks for a command that starts a new conversation instead of resuming the
    harness's last one in that directory. Resuming is right for a human reattaching to
    their own session, and wrong for a worker: a harness keys its history on the working
    directory, so a spawn into a path some earlier worker used inherits that worker's
    conversation — and replays its stale `DELIVERED:` line as if it were fresh work.

    Args:
        agent_provider: Provider key from the session, or None to use default.
        default_agent: Global default provider from settings, or None for DEFAULT_PROVIDER.
        fresh: Start a new conversation rather than resuming the directory's last one.
        system_prompt_file: Extra system instructions every invocation in the command
            starts with. Raises ``InstructionsUnsupportedError`` for an agent that has no flag.

    Returns:
        The shell command string to launch the agent.
    """
    provider = resolve_provider(agent_provider, default_agent)
    entry = PROVIDERS[provider]
    command = (entry.get("fresh") or entry["launch"]) if fresh else entry["launch"]
    if system_prompt_file is None:
        return command
    check_instructions_supported(provider)
    extra = f"{entry['instructions_flag']} {shlex.quote(str(system_prompt_file))}"
    return " || ".join(f"{part} {extra}" for part in command.split(" || "))
