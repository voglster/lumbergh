"""
Shared Pydantic models for the Lumbergh backend.
"""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class TmuxCommand(BaseModel):
    """A tmux window navigation command."""

    command: Literal[
        "next-window",
        "prev-window",
        "new-window",
        "copy-mode",
        "copy-mode-cancel",
        "page-up",
        "page-down",
    ]


class SendInput(BaseModel):
    """Input for sending text to a terminal session."""

    text: str
    send_enter: bool = True


class SelectOptionInput(BaseModel):
    """Which row of an on-screen option picker to answer with (0-based)."""

    index: int


class CommitInput(BaseModel):
    """Input for creating a git commit."""

    message: str


class AmendInput(BaseModel):
    """Input for amending a git commit."""

    message: str | None = None


class CheckoutInput(BaseModel):
    """Input for checking out a git branch."""

    branch: str
    reset_to: str | None = None


class CreateBranchInput(BaseModel):
    """Input for creating a branch at a specific commit."""

    name: str
    start_point: str | None = None


class BranchTargetInput(BaseModel):
    """Input specifying a target branch for fast-forward or rebase."""

    branch: str


class ResetToInput(BaseModel):
    """Input for resetting to a specific commit."""

    hash: str
    mode: str = "hard"  # "hard" | "soft"


class RewordInput(BaseModel):
    """Input for rewording a commit message."""

    hash: str
    message: str


class TodoItem(BaseModel):
    """A single todo item.

    ``id`` is how a todo is addressed; it is optional only so a client can post a row it
    just created without inventing one (``lumbergh.todos.save`` mints it).
    """

    id: str | None = None
    text: str
    done: bool
    description: str | None = None


class TodoList(BaseModel):
    """A list of todo items."""

    todos: list[TodoItem]


class ScratchpadContent(BaseModel):
    """Content for the scratchpad."""

    content: str


class PromptTemplate(BaseModel):
    """A reusable prompt template."""

    id: str
    name: str  # Short name for button
    prompt: str  # Full prompt text
    source_code: str | None = None  # Cloud share code (if linked)
    source_version: int | None = None  # Version from cloud
    auto_update: bool | None = None  # Auto-update from cloud


class PromptTemplateList(BaseModel):
    """A list of prompt templates."""

    templates: list[PromptTemplate]


class WorktreeConfig(BaseModel):
    """Configuration for creating a worktree session."""

    parent_repo: str  # Path to parent git repository
    branch: str  # Branch name to checkout/create
    create_branch: bool = False
    base_branch: str | None = None


class QuickWorktreeRequest(BaseModel):
    """Request for a one-click worktree — the repo to branch from, nothing else."""

    parent_repo: str


META_MAX_BYTES = 4096
INSTRUCTIONS_MAX_CHARS = 64_000


def check_meta_size(meta: dict[str, Any] | None) -> dict[str, Any] | None:
    """``meta`` is an opaque label for whoever started the session, not a data store."""
    if meta is not None and len(json.dumps(meta)) > META_MAX_BYTES:
        raise ValueError(f"meta must serialize to at most {META_MAX_BYTES} bytes")
    return meta


class SessionLaunchExtras(BaseModel):
    """What an outside dispatcher can hand a session it starts."""

    # Opaque, stored on the session and echoed by GET /api/sessions.
    meta: dict[str, Any] | None = None
    # Extra system instructions the agent starts with, and again on every reset/resume.
    append_system_prompt: str | None = Field(default=None, max_length=INSTRUCTIONS_MAX_CHARS)

    _meta_size = field_validator("meta")(check_meta_size)


class CreateSessionRequest(SessionLaunchExtras):
    """Request to create a new tmux session."""

    name: str = ""  # Auto-derived from workdir if empty
    workdir: str | None = None  # Required for direct, ignored for worktree
    description: str = ""
    mode: Literal["direct", "worktree"] = "direct"
    worktree: WorktreeConfig | None = None
    init_repo: bool = False  # Create dir + git init if it doesn't exist
    agent_provider: str | None = None  # Override global default agent provider
    tab_visibility: dict[str, bool] | None = None  # Override global tab visibility
    fork_from: str | None = None  # Start from this session's conversation, branched
    # Start the agent on a brand-new conversation instead of resuming the last one in
    # that directory. A harness keys its history on the working directory, so a session
    # created at a path some earlier session used inherits that session's conversation.
    fresh: bool = False


class SessionUpdate(BaseModel):
    """Request to update session metadata."""

    displayName: str | None = None  # noqa: N815 - API field name
    description: str | None = None
    workdir: str | None = None  # For scratch→project promotion
    scratch: bool | None = None  # Set to False to promote scratch→direct
    paused: bool | None = None
    agentProvider: str | None = None  # noqa: N815 - API field name
    tabVisibility: dict[str, bool] | None = None  # noqa: N815 - API field name
    cloudEnabled: bool | None = None  # noqa: N815 - API field name
    theOne: bool | None = None  # noqa: N815 - API field name


class TodoMoveRequest(BaseModel):
    """Request to move a todo between sessions."""

    target_session: str
    todo_id: str


class CherryPickInput(BaseModel):
    """Input for cherry-picking a commit."""

    hash: str


class RevertFileInput(BaseModel):
    """Input for reverting a single file."""

    path: str


class DeleteBranchInput(BaseModel):
    """Input for deleting a git branch."""

    branch: str
    delete_remote: bool = False
    remote_only: bool = False


class DeleteTagInput(BaseModel):
    """Input for deleting a git tag."""

    tag: str
    delete_remote: bool = False


class StatusSummaryInput(BaseModel):
    """Input for generating a status summary."""

    text: str
