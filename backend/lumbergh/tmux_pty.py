"""
PTY-based tmux session attachment for bidirectional terminal I/O.

On Unix this uses the standard `pty` module to fork a tmux attach.
On Windows this uses `pywinpty` to spawn `psmux` (a PowerShell-based tmux
clone, installed via `uv tool install psmux`). psmux speaks enough of the
tmux CLI that libtmux mostly works against it, with a few subprocess
fallbacks for `-F` format-flag incompatibilities.
"""

import asyncio
import logging
import os
import re
import struct
import subprocess
import sys
from collections.abc import Callable

import libtmux
from libtmux._internal.query_list import ObjectDoesNotExist

from lumbergh.constants import TMUX_CMD
from lumbergh.targets import Window

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

if not IS_WINDOWS:
    import fcntl  # type: ignore
    import pty  # type: ignore
    import termios  # type: ignore


def _tmux_server() -> libtmux.Server:
    return libtmux.Server(tmux_bin=TMUX_CMD)


def list_tmux_sessions() -> list[dict]:
    """List all available tmux sessions."""
    try:
        server = _tmux_server()
        sessions = server.sessions
        return [
            {
                "name": s.name,
                "id": s.id,
                "windows": len(s.windows),
                "attached": bool(s.session_attached),
            }
            for s in sessions
        ]
    except Exception:
        return []


def get_session_pane_id(session_name: str) -> str:
    """Get the active pane ID for a session."""
    server = _tmux_server()
    try:
        session = server.sessions.get(session_name=session_name)
        if session:
            window = session.active_window
            pane = window.active_pane
            if pane is not None and pane.id is not None:
                return pane.id
    except ObjectDoesNotExist:
        pass
    except Exception:  # noqa: S110 - falls through to psmux fallback / ValueError
        pass

    # Fallback for psmux: libtmux's -F format flags don't always work.
    if IS_WINDOWS:
        try:
            result = subprocess.run(
                [TMUX_CMD, "display-message", "-t", session_name, "-p", "#{pane_id}"],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except Exception:  # noqa: S110 - fallback path, ValueError raised below
            pass

    raise ValueError(f"Session '{session_name}' not found or no active pane")


def _status_top_offset(status: str, position: str, client_h: str, window_h: str) -> int:
    """Rows the pane content is pushed down by a top status bar.

    ``capture-pane`` returns only the pane, but tmux draws its status bar above
    the pane when ``status-position`` is ``top``. The live screen therefore has
    pane content starting one (or more, for multi-line status) rows down. The
    snapshot must match that offset; otherwise every positioned line lands one
    row high, the status row gets clobbered, and tmux's later incremental
    redraws — which use the real screen coordinates — drift permanently.

    The status height is ``client_height - window_height`` when a client is
    attached (the only time a snapshot is sent); we fall back to a single line
    if those aren't available.
    """
    if status in ("", "off", "0") or position != "top":
        return 0
    try:
        lines = int(client_h) - int(window_h)
    except (ValueError, TypeError):
        lines = 1
    return lines if lines > 0 else 1


def capture_pane_content(target: str) -> str:
    """Capture the current visible content of the active pane.

    Returns the terminal content with ANSI escape codes preserved.
    Uses a single ``tmux capture-pane`` subprocess call instead of
    libtmux (which spawns 4+ subprocesses per call for session/window/pane
    resolution and can cause GIL contention when called concurrently).
    """
    # Capture only the visible pane (no scrollback). Then re-emit each line
    # with explicit absolute cursor positioning into a freshly cleared
    # screen. The naive ``\n``-joined dump that capture-pane returns has no
    # row anchoring — when xterm.js writes it sequentially, any extra
    # newlines (or a buffer that's already mid-scroll from a prior session)
    # offsets every row by one and the visible state never recovers until a
    # manual refit. Positioning each line absolutely makes the snapshot
    # idempotent regardless of the receiving xterm's cursor state.
    try:
        result = subprocess.run(
            [
                TMUX_CMD,
                "capture-pane",
                "-t",
                target,
                "-p",  # print to stdout
                "-e",  # include escape sequences (ANSI colors)
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if result.returncode != 0:
            return ""
        lines = result.stdout.splitlines()

        # Fetch cursor position plus the status-bar geometry in one call. The
        # status fields let us offset the snapshot when the bar sits at the top
        # (see _status_top_offset); the cursor fields restore the prompt.
        top_offset = 0
        cursor: tuple[int, int, bool] | None = None
        try:
            info_result = subprocess.run(
                [
                    TMUX_CMD,
                    "display-message",
                    "-t",
                    target,
                    "-p",
                    "#{cursor_x},#{cursor_y},#{?cursor_flag,1,0},"
                    "#{status},#{status-position},#{client_height},#{window_height}",
                ],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=2,
            )
            if info_result.returncode == 0:
                fields = info_result.stdout.strip().split(",")
                if len(fields) == 7:
                    cx_str, cy_str, vis_str, status, position, client_h, window_h = fields
                    top_offset = _status_top_offset(status, position, client_h, window_h)
                    cursor = (int(cx_str), int(cy_str), vis_str == "1")
        except Exception:  # noqa: S110 - cursor/status probe is best-effort
            pass

        # Reset attributes, clear screen, home cursor, then absolute-position
        # each pane line below the status bar (top_offset is 0 unless the bar
        # is at the top).
        parts = ["\x1b[0m\x1b[H\x1b[2J"]
        for i, line in enumerate(lines):
            parts.append(f"\x1b[{top_offset + i + 1};1H{line}\x1b[0m")

        # Restore tmux's actual cursor position at the end. Without this the
        # cursor lands wherever the last positioned write left it (usually the
        # bottom-most non-empty row), and subsequent keystroke echoes from tmux
        # — which don't carry their own positioning — get drawn at that wrong
        # row instead of at the user's prompt. That's the "typed text shows up
        # outside the prompt box" first-paint corruption. cursor_x/y are
        # 0-indexed and pane-relative, so add the same top_offset.
        if cursor is not None:
            cx, cy, visible = cursor
            parts.append(f"\x1b[{top_offset + cy + 1};{cx + 1}H")
            # Match tmux's cursor visibility (DECSET 25 = show, DECRST = hide)
            parts.append("\x1b[?25h" if visible else "\x1b[?25l")

        return "".join(parts)
    except Exception:
        return ""


def capture_pane_title(target: str) -> str:
    """Return the active pane's OSC-set title (``#{pane_title}``), or "".

    A single lightweight ``display-message`` call. Failures degrade to an empty
    string, in which case ``osc_title`` detection rules simply do not match.
    """
    try:
        result = subprocess.run(
            [TMUX_CMD, "display-message", "-t", target, "-p", "#{pane_title}"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
        )
        if result.returncode != 0:
            return ""
        return result.stdout.strip()
    except Exception:
        return ""


def capture_pane_geometry(target: str) -> str:
    """The active pane's size as ``"<cols>x<rows>"``, or "" if tmux will not say.

    Resizing a pane makes the agent redraw itself, which every content-based
    check reads as activity — so the monitor needs to know the shape changed.
    """
    try:
        result = subprocess.run(
            [TMUX_CMD, "display-message", "-t", target, "-p", "#{pane_width}x#{pane_height}"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
        )
        if result.returncode != 0:
            return ""
        return result.stdout.strip()
    except Exception:
        return ""


def refresh_client(session_name: str) -> bool:
    """Force tmux to redraw every client attached to a session.

    ``capture_pane_content`` reconstructs only the pane cells, so it can never
    reproduce the status bar or pane borders — that's why a snapshot-based
    repaint drops tmux decorations. ``tmux refresh-client`` instead makes tmux
    stream a genuine full redraw (pane + status line + borders) down each
    attached client's tty. For our pooled PTY that tty is the WebSocket bridge,
    so the redraw reaches the browser through the normal broadcast loop.

    Returns True if at least one client was refreshed.
    """
    try:
        listing = subprocess.run(
            [TMUX_CMD, "list-clients", "-t", session_name, "-F", "#{client_tty}"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
        )
        if listing.returncode != 0:
            return False

        refreshed = False
        for tty in listing.stdout.splitlines():
            tty = tty.strip()
            if not tty:
                continue
            result = subprocess.run(
                [TMUX_CMD, "refresh-client", "-t", tty],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=2,
            )
            if result.returncode == 0:
                refreshed = True
        return refreshed
    except Exception:
        return False


def capture_pane_text(target: str, lines: int | None = None) -> str:
    """Plain, newline-separated pane text (no ANSI) — for reading, not rendering."""
    cmd = [TMUX_CMD, "capture-pane", "-t", target, "-p"]
    if lines:
        cmd += ["-S", str(-lines)]
    try:
        result = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=5
        )
        if result.returncode != 0:
            return ""
        return result.stdout.rstrip("\n")
    except Exception:
        return ""


def list_session_window_specs(session: str) -> list[Window]:
    """Every window in a session as (id, index, name), or [] on any failure."""
    try:
        result = subprocess.run(
            [
                TMUX_CMD,
                "list-windows",
                "-t",
                session,
                "-F",
                "#{window_id}\t#{window_index}\t#{window_name}",
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
        )
        if result.returncode != 0:
            return []
        windows = []
        for line in result.stdout.splitlines():
            fields = line.split("\t")
            if len(fields) == 3 and all(f.strip() for f in fields[:2]):
                windows.append(Window(fields[0].strip(), fields[1].strip(), fields[2].strip()))
        return windows
    except Exception:
        return []


def list_session_windows(session: str) -> list[str]:
    """Window names in a session, or [] on any failure."""
    return [w.name for w in list_session_window_specs(session)]


def _pane_pids(target: str) -> list[int]:
    """Root pids of every pane in ``target`` (a session, session:window, or window id)."""
    try:
        result = subprocess.run(
            [TMUX_CMD, "list-panes", "-t", target, "-F", "#{pane_pid}"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
        )
        if result.returncode != 0:
            # A ref tmux won't resolve reads downstream as "no agent lives here", which
            # is indistinguishable from a finished session — log it so an unaddressable
            # target can't go quiet for hours.
            logger.warning(
                "tmux could not resolve target %r: %s", target, result.stderr.strip() or "no stderr"
            )
            return []
        return [int(x) for x in result.stdout.split() if x.strip().isdigit()]
    except Exception:
        return []


def _read_process_tree() -> tuple[dict[int, list[int]], dict[int, str]]:
    """One /proc snapshot: pid→children and pid→command-name."""
    children: dict[int, list[int]] = {}
    comm: dict[int, str] = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return children, comm
    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
                data = f.read()
        except OSError:
            continue
        # `/proc/<pid>/stat` is "<pid> (<comm>) <state> <ppid> …"; comm can itself
        # hold spaces and parens, so slice on the last ')' rather than splitting.
        try:
            command = data[data.index("(") + 1 : data.rindex(")")]
            ppid = int(data[data.rindex(")") + 2 :].split()[1])
        except (ValueError, IndexError):
            continue
        comm[pid] = command
        children.setdefault(ppid, []).append(pid)
    return children, comm


def _subtree_commands(
    root_pids: list[int], children: dict[int, list[int]], comm: dict[int, str]
) -> set[str]:
    names: set[str] = set()
    seen: set[int] = set()
    stack = list(root_pids)
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        if pid in comm:
            names.add(comm[pid])
        stack.extend(children.get(pid, []))
    return names


def _foreground_commands_lookup(target: str) -> set[str]:
    """Fallback for hosts without /proc: each pane's foreground command only."""
    try:
        result = subprocess.run(
            [TMUX_CMD, "list-panes", "-t", target, "-F", "#{pane_current_command}"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
        )
        if result.returncode != 0:
            return set()
        return {line.strip() for line in result.stdout.splitlines() if line.strip()}
    except Exception:
        return set()


def build_pane_commands_lookup() -> Callable[[str], set[str]]:
    """A ``target -> {command names in its panes' process trees}`` lookup.

    The /proc snapshot is taken once here and shared across every target in a
    discovery pass, so scanning the process table costs one walk per pass, not
    one per window. Using the whole tree (not just the foreground command) means
    an agent that has shelled out to a tool — ``uv``, ``pytest`` — is still seen,
    because the agent stays its ancestor. On a host without /proc, falls back to
    each pane's foreground command (best-effort; /proc is the intended path).
    """
    if not os.path.isdir("/proc"):
        return _foreground_commands_lookup
    children, comm = _read_process_tree()

    def lookup(target: str) -> set[str]:
        return _subtree_commands(_pane_pids(target), children, comm)

    return lookup


def send_text(session_name: str, text: str) -> bool:
    """Type a line of input into the session's pane (literal text, then Enter)."""
    try:
        for args in (
            ["send-keys", "-t", session_name, "-l", "--", text],
            ["send-keys", "-t", session_name, "Enter"],
        ):
            r = subprocess.run(
                [TMUX_CMD, *args],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            if r.returncode != 0:
                return False
        return True
    except Exception:
        return False


def send_key(session_name: str, key: str = "Enter") -> bool:
    """Send a single named key (e.g. ``Enter``) with no literal text.

    Used to answer a startup dialog whose default is already the right choice —
    the folder-trust prompt, whose highlighted option is "Yes, I trust this
    folder" — without typing anything into an input box.
    """
    try:
        r = subprocess.run(
            [TMUX_CMD, "send-keys", "-t", session_name, key],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return r.returncode == 0
    except Exception:
        return False


def kill_tmux_session(session_name: str) -> bool:
    """Kill a tmux session outright, e.g. to unwind a session that never got its brief."""
    try:
        r = subprocess.run(
            [TMUX_CMD, "kill-session", "-t", session_name],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return r.returncode == 0
    except Exception:
        return False


def kill_tmux_window(target: str) -> bool:
    """Kill a single window (session:window), leaving sibling windows alive."""
    try:
        r = subprocess.run(
            [TMUX_CMD, "kill-window", "-t", target],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return r.returncode == 0
    except Exception:
        return False


def create_tmux_window(*args, **kwargs):
    """Re-exported from routers.sessions (which owns venv/launch-command logic) to avoid a circular import."""
    from lumbergh.routers.sessions import create_tmux_window as _create_tmux_window

    return _create_tmux_window(*args, **kwargs)


def capture_scrollback(session_name: str, max_lines: int = 500) -> str:
    """Capture scrollback history from the active pane (plain text, no ANSI).

    Returns up to ``max_lines`` lines from the scrollback buffer.
    """
    try:
        result = subprocess.run(
            [
                TMUX_CMD,
                "capture-pane",
                "-t",
                session_name,
                "-p",  # print to stdout
                "-S",
                str(-max_lines),  # N lines before visible area
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if result.returncode != 0:
            return ""
        return result.stdout.rstrip("\n")
    except Exception:
        return ""


def _session_exists(session_name: str) -> bool:
    """Check whether a tmux/psmux session exists.

    On Windows, libtmux's session lookup against psmux is unreliable, so
    fall back to `has-session` / `list-sessions` text parsing.
    """
    try:
        server = _tmux_server()
        if server.sessions.get(session_name=session_name) is not None:
            return True
    except Exception:  # noqa: S110 - falls through to Windows fallback / False
        pass

    if IS_WINDOWS:
        try:
            result = subprocess.run(
                [TMUX_CMD, "has-session", "-t", session_name],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if result.returncode == 0:
                return True
        except Exception:  # noqa: S110 - try list-sessions next
            pass
        try:
            result = subprocess.run(
                [TMUX_CMD, "list-sessions"],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if result.returncode == 0:
                pattern = re.compile(rf"^{re.escape(session_name)}:")
                for line in result.stdout.splitlines():
                    if pattern.match(line):
                        return True
        except Exception:  # noqa: S110 - last resort, return False below
            pass

    return False


def _exec_tmux_attach(session_name: str) -> None:
    """Replace the current (forked child) process with `tmux attach-session`.

    Sets TERM if unset so tmux can initialize a terminfo entry. Without this,
    daemon-launched parents (systemd, docker, cron, supervisord) inherit no
    TERM and tmux exits at startup with
    `open terminal failed: terminal does not support clear`. setdefault
    preserves any explicit TERM the operator passes in.

    ``-T hyperlinks`` tells tmux this client understands OSC 8 links. tmux keeps
    the links an agent prints (a ticket name with its URL behind it) but strips
    them for any client that hasn't declared the feature, which left xterm.js
    showing blue text with nothing to click.
    """
    os.environ.setdefault("TERM", "xterm-256color")
    os.execlp(
        TMUX_CMD,
        TMUX_CMD,
        "-T",
        "hyperlinks",
        "attach-session",
        "-t",
        session_name,
    )


class TmuxPtySession:
    """Manages a PTY connected to a tmux/psmux session for bidirectional I/O.

    Uses standard `pty` on Unix and `pywinpty` on Windows.
    """

    def __init__(self, session_name: str):
        self.session_name = session_name
        # Unix-only fields
        self.master_fd: int | None = None
        self.pid: int | None = None
        # Windows-only field (winpty.PTY)
        self.pty_win = None
        self.cols = 80
        self.rows = 24

    def spawn(self) -> None:
        """Spawn a PTY running tmux attach."""
        if not _session_exists(self.session_name):
            raise ValueError(f"Session '{self.session_name}' not found")

        if IS_WINDOWS:
            self._spawn_windows()
        else:
            self._spawn_unix()

    def _spawn_unix(self) -> None:
        pid, fd = pty.fork()  # type: ignore

        if pid == 0:
            # Child process - exec tmux attach
            _exec_tmux_attach(self.session_name)
        else:
            self.pid = pid
            self.master_fd = fd
            flags = fcntl.fcntl(fd, fcntl.F_GETFL)  # type: ignore
            fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)  # type: ignore
            self._set_winsize(self.cols, self.rows)

    def _spawn_windows(self) -> None:
        import shutil

        import winpty  # type: ignore[import-not-found]

        cmd_path = shutil.which(TMUX_CMD)
        if not cmd_path:
            raise FileNotFoundError(
                f"Could not find {TMUX_CMD} in PATH (install with: uv tool install psmux)"
            )

        pty_win = winpty.PTY(self.cols, self.rows)
        pty_win.spawn(cmd_path, f"attach-session -t {self.session_name}")
        self.pty_win = pty_win

    def _set_winsize(self, cols: int, rows: int) -> None:
        """Set the PTY window size."""
        self.cols = cols
        self.rows = rows
        if IS_WINDOWS:
            if self.pty_win is not None:
                self.pty_win.set_size(cols, rows)
            return

        if self.master_fd is None:
            return
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)  # type: ignore

    def resize(self, cols: int, rows: int) -> None:
        """Resize the terminal."""
        self._set_winsize(cols, rows)

    def write(self, data: bytes) -> None:
        """Write data to the PTY (send keystrokes to terminal)."""
        if IS_WINDOWS:
            if self.pty_win is not None:
                self.pty_win.write(data.decode("utf-8", errors="replace"))
            return

        if self.master_fd is not None:
            os.write(self.master_fd, data)

    async def write_async(self, data: bytes) -> None:
        """Write data to the PTY with proper backpressure handling.

        On Unix, handles short writes and BlockingIOError on non-blocking
        fds, which is critical for large pastes that exceed the kernel's
        PTY input buffer (~4KB). On Windows, pywinpty handles buffering
        internally so we just delegate to the synchronous write.
        """
        if IS_WINDOWS:
            self.write(data)
            return

        if self.master_fd is None:
            return
        loop = asyncio.get_event_loop()
        offset = 0
        while offset < len(data):
            try:
                written = os.write(self.master_fd, data[offset:])
                offset += written
            except BlockingIOError:
                # PTY buffer full - wait for it to drain using epoll/kqueue
                writable = asyncio.Event()
                loop.add_writer(self.master_fd, writable.set)
                try:
                    await writable.wait()
                finally:
                    loop.remove_writer(self.master_fd)

    def read(self) -> bytes | None:
        """Read available data from the PTY (non-blocking).

        Returns:
            bytes: Data read from PTY
            b'': EOF/PTY died (session terminated)
            None: No data available yet (non-blocking)
        """
        if IS_WINDOWS:
            if self.pty_win is None:
                return b""
            try:
                data = self.pty_win.read(blocking=False)
                if not data:
                    if not self.pty_win.isalive():
                        return b""
                    return None
                return data.encode("utf-8", errors="replace")
            except Exception:
                return b""

        if self.master_fd is None:
            return b""  # Already closed
        try:
            return os.read(self.master_fd, 4096)
        except BlockingIOError:
            return None  # No data yet
        except OSError:
            return b""  # PTY died

    def is_alive(self) -> bool:
        """Check if the underlying tmux session still exists."""
        return _session_exists(self.session_name)

    def close(self) -> None:
        """Close the PTY connection."""
        if IS_WINDOWS:
            if self.pty_win is not None:
                del self.pty_win
                self.pty_win = None
            return

        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None

        if self.pid is not None:
            try:
                os.kill(self.pid, 9)
                os.waitpid(self.pid, 0)
            except (OSError, ChildProcessError):
                pass
            self.pid = None

    async def run(self, websocket) -> None:
        """
        Main loop: bridge WebSocket <-> PTY.

        Reads from PTY and sends to WebSocket.
        Receives from WebSocket and writes to PTY.
        """

        self.spawn()

        read_task = asyncio.create_task(self._read_loop(websocket))
        write_task = asyncio.create_task(self._write_loop(websocket))

        try:
            # Wait for either task to complete (usually due to disconnect)
            _done, pending = await asyncio.wait(
                [read_task, write_task],
                return_when=asyncio.FIRST_COMPLETED,
            )

            # Cancel pending tasks
            for task in pending:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        finally:
            self.close()

    async def _read_loop(self, websocket) -> None:
        """Read from PTY and send to WebSocket."""
        loop = asyncio.get_event_loop()

        while True:
            # Use asyncio to wait for data on the PTY fd
            try:
                await asyncio.sleep(0.01)  # Small delay to prevent busy loop
                data = await loop.run_in_executor(None, self.read)
                if data:
                    await websocket.send_json(
                        {
                            "type": "output",
                            "data": data.decode("utf-8", errors="replace"),
                        }
                    )
            except Exception:
                break

    async def _write_loop(self, websocket) -> None:
        """Receive from WebSocket and write to PTY."""
        from fastapi import WebSocketDisconnect

        try:
            while True:
                message = await websocket.receive_json()

                if message.get("type") == "input":
                    data = message.get("data", "")
                    if data:
                        await self.write_async(data.encode("utf-8"))

                elif message.get("type") == "resize":
                    cols = message.get("cols", 80)
                    rows = message.get("rows", 24)
                    self.resize(cols, rows)

        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: S110 - cleanup on disconnect
            pass
