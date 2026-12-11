"""Read shell history files (zsh, bash, fish, PowerShell) into timestamped commands."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class Command:
    text: str
    when: datetime | None  # None when the shell didn't record a timestamp
    shell: str


def _home() -> Path:
    return Path(os.environ.get("SHELLWRAPPED_HOME") or Path.home())


def unmetafy(raw: bytes) -> bytes:
    """zsh stores bytes >= 0x80 'metafied': 0x83 followed by the byte XOR 0x20."""
    if b"\x83" not in raw:
        return raw
    out = bytearray()
    it = iter(raw)
    for b in it:
        if b == 0x83:
            nxt = next(it, None)
            if nxt is not None:
                out.append(nxt ^ 0x20)
        else:
            out.append(b)
    return bytes(out)


def _ts(s: str) -> datetime | None:
    try:
        v = int(s)
        return datetime.fromtimestamp(v) if 0 < v < 4_102_444_800 else None
    except (ValueError, OSError, OverflowError):
        return None


ZSH_EXT = re.compile(r"^: (\d+):\d+;(.*)$", re.S)


def parse_zsh(raw: bytes) -> list[Command]:
    text = unmetafy(raw).decode("utf-8", errors="replace")
    out: list[Command] = []
    buf: list[str] = []
    when = None
    for line in text.split("\n"):
        if buf:  # inside a multi-line command (previous line ended with a backslash)
            buf.append(line)
            if not line.endswith("\\"):
                out.append(Command("\n".join(buf), when, "zsh"))
                buf = []
            continue
        m = ZSH_EXT.match(line)
        cmd, when = (m.group(2), _ts(m.group(1))) if m else (line, None)
        if not cmd.strip():
            continue
        if cmd.endswith("\\"):
            buf = [cmd]
        else:
            out.append(Command(cmd, when, "zsh"))
    if buf:
        out.append(Command("\n".join(buf), when, "zsh"))
    return out


def parse_bash(raw: bytes) -> list[Command]:
    out, when = [], None
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if line.startswith("#") and line[1:].isdigit():  # HISTTIMEFORMAT timestamps
            when = _ts(line[1:])
            continue
        if line.strip():
            out.append(Command(line, when, "bash"))
            when = None
    return out


def parse_fish(raw: bytes) -> list[Command]:
    out: list[Command] = []
    cmd = None
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if line.startswith("- cmd: "):
            if cmd is not None:
                out.append(Command(cmd, None, "fish"))
            cmd = line[7:].replace("\\n", "\n").replace("\\\\", "\\")
        elif line.startswith("  when: ") and cmd is not None:
            out.append(Command(cmd, _ts(line[8:].strip()), "fish"))
            cmd = None
    if cmd is not None:
        out.append(Command(cmd, None, "fish"))
    return out


def parse_powershell(raw: bytes) -> list[Command]:
    text = raw.decode("utf-8-sig", errors="replace")
    out, buf = [], []
    for line in text.splitlines():
        buf.append(line)
        if line.endswith("`"):
            continue
        cmd = "\n".join(buf)
        buf = []
        if cmd.strip():
            out.append(Command(cmd, None, "powershell"))
    return out


def detect_shell(path: Path) -> str:
    """Guess a history file's format from its contents, falling back to its name."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        head = b""
    first = next((l for l in head.splitlines() if l.strip()), b"")
    if re.match(rb"^: \d+:\d+;", first):
        return "zsh"
    if first.startswith(b"- cmd: "):
        return "fish"
    name = path.name.lower()
    if "zsh" in name or "zhist" in name or name == ".histfile":
        return "zsh"
    if "fish" in name:
        return "fish"
    if "consolehost_history" in name:
        return "powershell"
    return "bash"


def history_files(home: Path | None = None) -> list[tuple[Path, str]]:
    h = home or _home()
    appdata = Path(os.environ.get("APPDATA", h / "AppData/Roaming"))
    candidates = []
    if os.environ.get("HISTFILE"):
        p = Path(os.environ["HISTFILE"])
        candidates.append((p, "zsh" if "zsh" in p.name or "zhist" in p.name else "bash"))
    candidates += [
        (h / ".zsh_history", "zsh"), (h / ".zhistory", "zsh"), (h / ".histfile", "zsh"),
        (h / ".bash_history", "bash"),
        (h / ".local/share/fish/fish_history", "fish"),
        (appdata / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt", "powershell"),
        (h / ".local/share/powershell/PSReadLine/ConsoleHost_history.txt", "powershell"),
    ]
    seen, out = set(), []
    for p, shell in candidates:
        try:
            rp = p.resolve()
            if rp not in seen and rp.is_file() and rp.stat().st_size > 0:
                seen.add(rp)
                out.append((rp, shell))
        except OSError:
            continue
    return out


PARSERS = {"zsh": parse_zsh, "bash": parse_bash, "fish": parse_fish, "powershell": parse_powershell}


def load(files: list[tuple[Path, str]] | None = None) -> list[Command]:
    commands: list[Command] = []
    for path, shell in files if files is not None else history_files():
        try:
            commands += PARSERS[shell](path.read_bytes())
        except OSError:
            continue
    return commands
