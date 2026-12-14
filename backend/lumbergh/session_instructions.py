"""Extra system instructions a session's agent starts with, kept as one file per session.

The agent reads them through a flag that names a file (``--append-system-prompt-file``)
rather than taking the text on its command line: the launch command is typed into the
pane with ``tmux send-keys``, where a newline in the text would press Enter. The file
outlives the launch so a reset or resume starts the agent with the same instructions.
"""

from pathlib import Path

from lumbergh.db_utils import CONFIG_DIR

INSTRUCTIONS_DIR = CONFIG_DIR / "session_instructions"


def path_for(session: str) -> Path:
    return INSTRUCTIONS_DIR / f"{session.replace(':', '__')}.md"


def write(session: str, text: str) -> Path:
    path = path_for(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def stored_file(record: dict) -> Path | None:
    """The instructions file a session record points at, if it still exists."""
    stored = record.get("append_system_prompt_file")
    if not stored:
        return None
    path = Path(stored)
    return path if path.exists() else None


def remove(session: str) -> None:
    path_for(session).unlink(missing_ok=True)
