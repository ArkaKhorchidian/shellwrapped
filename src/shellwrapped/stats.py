"""Turn shell history into a year in review."""
from __future__ import annotations

import math
import re
import shlex
import shutil
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .history import Command

# Common fat-fingers -> what was meant.
TYPOS = {
    "gti": "git", "got": "git", "gut": "git", "igt": "git", "tgi": "git", "gi": "git", "gitp": "git",
    "sl": "ls", "l": "ls", "lls": "ls", "ks": "ls", "cd..": "cd ..", "cd-": "cd -", "dc": "cd",
    "claer": "clear", "clera": "clear", "cler": "clear", "celar": "clear", "exti": "exit", "eixt": "exit",
    "exi": "exit", "sudp": "sudo", "suod": "sudo", "sduo": "sudo", "grpe": "grep", "gerp": "grep", "rgep": "grep",
    "pyhton": "python", "pytohn": "python", "pyton": "python", "phyton": "python", "pytho": "python",
    "pthon": "python", "pyhton3": "python3", "pythno": "python", "nmp": "npm", "npn": "npm", "mpm": "npm",
    "nom": "npm", "dokcer": "docker", "docekr": "docker", "dcoker": "docker", "kubeclt": "kubectl",
    "kubctl": "kubectl", "kuebctl": "kubectl", "vmi": "vim", "ivm": "vim", "cim": "vim", "nivm": "nvim",
    "nvmi": "nvim", "mkdri": "mkdir", "mkidr": "mkdir", "mdkir": "mkdir", "tocuh": "touch", "touhc": "touch",
    "brwe": "brew", "berw": "brew", "carog": "cargo", "cargp": "cargo", "yran": "yarn", "ymal": "yaml",
    "pnmp": "pnpm", "code.": "code .", "ssj": "ssh", "shh": "ssh", "mv-": "mv", "car": "cat", "cta": "cat",
}

CATEGORIES = {
    "git": "git", "gh": "git", "lazygit": "git", "tig": "git",
    "docker": "containers", "docker-compose": "containers", "podman": "containers", "kubectl": "containers",
    "k9s": "containers", "helm": "containers", "minikube": "containers", "kind": "containers",
    "python": "python", "python3": "python", "pip": "python", "pip3": "python", "uv": "python", "uvx": "python",
    "poetry": "python", "pytest": "python", "ipython": "python", "jupyter": "python", "conda": "python",
    "node": "javascript", "npm": "javascript", "npx": "javascript", "pnpm": "javascript", "yarn": "javascript",
    "bun": "javascript", "deno": "javascript", "tsc": "javascript",
    "cargo": "rust", "rustc": "rust", "rustup": "rust", "go": "go",
    "vim": "editors", "nvim": "editors", "vi": "editors", "nano": "editors", "emacs": "editors", "code": "editors",
    "cursor": "editors", "hx": "editors", "micro": "editors", "subl": "editors",
    "aws": "cloud", "gcloud": "cloud", "az": "cloud", "terraform": "cloud", "tofu": "cloud", "pulumi": "cloud",
    "flyctl": "cloud", "vercel": "cloud", "wrangler": "cloud",
    "cd": "navigation", "ls": "navigation", "ll": "navigation", "la": "navigation", "pwd": "navigation",
    "tree": "navigation", "z": "navigation", "zoxide": "navigation", "eza": "navigation", "exa": "navigation",
    "ssh": "remote", "scp": "remote", "rsync": "remote", "mosh": "remote",
}

PERSONAS = {
    "git": ("The Git Whisperer", "Version control is your love language."),
    "containers": ("The Container Captain", "If it doesn't run in Docker, does it run at all?"),
    "python": ("The Pythonista", "import antigravity, every single day."),
    "javascript": ("The JS Juggler", "node_modules is, technically, your home directory."),
    "rust": ("The Rustacean", "The borrow checker and you are on a first-name basis."),
    "go": ("The Gopher", "if err != nil, you'll handle it."),
    "editors": ("The Editor Devotee", "You live in your editor and visit the shell."),
    "cloud": ("The Cloud Wrangler", "Your infrastructure has more commands than your apps."),
    "navigation": ("The Navigator", "cd, ls, cd, ls. You always know where you are."),
    "remote": ("The Remote Operator", "Your laptop is mostly a window into other machines."),
}

SEGMENT = re.compile(r"\s*(?:\|\||&&|\||;)\s*")
WRAPPERS = {"sudo", "doas", "time", "nohup", "env", "exec", "command", "builtin", "noglob", "caffeinate", "watch"}
SECRETISH = re.compile(r"[A-Za-z0-9_\-+/=]{20,}")


def redact(cmd: str) -> str:
    """Hide anything that looks like a token or password before a command is ever displayed."""
    cmd = re.sub(r"(://[^:/\s@]+:)[^@\s]+@", r"\1•••@", cmd)
    cmd = re.sub(r"(?i)((?:token|key|secret|password|passwd|auth)[\w-]*\s*[=:]\s*)\S+", r"\1•••", cmd)

    def hide(m):
        s = m.group(0)
        counts = {c: s.count(c) for c in set(s)}
        ent = -sum(n / len(s) * math.log2(n / len(s)) for n in counts.values())
        return s[:4] + "•••" if ent > 3.6 and any(c.isdigit() for c in s) and any(c.isalpha() for c in s) else s
    return SECRETISH.sub(hide, cmd)


def programs(cmd: str) -> list[str]:
    """The program run by each segment of a command line (`sudo` and friends unwrapped)."""
    out = []
    for seg in SEGMENT.split(cmd.strip()):
        try:
            words = shlex.split(seg, posix=True)
        except ValueError:
            words = seg.split()
        while words:  # strip FOO=bar assignments and wrappers like sudo/env/time, in any order
            if "=" in words[0] and not words[0].startswith("="):
                words = words[1:]
            elif words[0] in WRAPPERS:
                words = words[1:]
                while words and words[0].startswith("-"):
                    words = words[1:]
            else:
                break
        if words:
            out.append(words[0].rsplit("/", 1)[-1])
    return out


@dataclass
class Wrapped:
    year: int | None
    commands: int = 0
    unique: int = 0
    has_time: bool = False
    shells: list[str] = field(default_factory=list)
    top: list[tuple[str, int]] = field(default_factory=list)
    top_line: tuple[str, int] | None = None
    git: list[tuple[str, int]] = field(default_factory=list)
    categories: list[tuple[str, int]] = field(default_factory=list)
    typos: list[tuple[str, str, int]] = field(default_factory=list)  # (typed, meant, count)
    typo_total: int = 0
    sudo: int = 0
    sudo_bang: int = 0
    force_push: int = 0
    rm_rf: int = 0
    clears: int = 0
    cd_ls: int = 0
    longest: int = 0
    pipes_record: int = 0
    active_days: int = 0
    busiest_day: date | None = None
    busiest_day_count: int = 0
    peak_hour: int | None = None
    night_share: float = 0.0
    longest_session_min: int = 0
    by_hour: list[int] = field(default_factory=lambda: [0] * 24)
    persona: tuple[str, str] = ("The Generalist", "A little bit of everything.")


def compute(commands: list[Command], year: int | None) -> Wrapped:
    timed = [c for c in commands if c.when is not None]
    if year is not None and timed:
        commands = [c for c in commands if c.when is not None and c.when.year == year]
        timed = commands
    w = Wrapped(year=year if timed else None)
    if not commands:
        return w
    w.commands = len(commands)
    w.shells = sorted({c.shell for c in commands})
    lines = [c.text.strip() for c in commands]
    w.unique = len(set(lines))

    progs: Counter[str] = Counter()
    git_sub: Counter[str] = Counter()
    typo_hits: Counter[str] = Counter()
    prev_cd = False
    for line in lines:
        ps = programs(line)
        progs.update(ps)
        low = line.lower()
        first = line.split()[0] if line.split() else ""
        if first in TYPOS and shutil.which(first) is None:
            typo_hits[first] += 1
        elif low.strip() in TYPOS:  # e.g. "cd.." typed literally, without the space
            typo_hits[low.strip()] += 1
        if re.match(r"^\s*(sudo|doas)\s", line):
            w.sudo += 1
        if re.match(r"^\s*sudo\s+!!", line):
            w.sudo_bang += 1
        if re.search(r"\bgit\s+push\b.*(--force\b|-f\b|--force-with-lease)", line):
            w.force_push += 1
        if re.search(r"\brm\s+-(rf|fr|Rf|fR)\b", line):
            w.rm_rf += 1
        if ps[:1] == ["clear"] or line in ("cls", "reset"):
            w.clears += 1
        if prev_cd and ps[:1] in (["ls"], ["ll"], ["la"], ["eza"], ["exa"]):
            w.cd_ls += 1
        prev_cd = ps[:1] == ["cd"]
        if "git" in ps:
            m = re.search(r"\bgit\s+(?:-C\s+\S+\s+)?([a-z][a-z-]*)", line)
            if m:
                git_sub[m.group(1)] += 1
        w.longest = max(w.longest, len(line))
        w.pipes_record = max(w.pipes_record, line.count("|") - 2 * line.count("||"))

    w.top = progs.most_common(10)
    line_counts = Counter(l for l in lines if len(l) > 2)
    if line_counts:
        top_line, n = line_counts.most_common(1)[0]
        w.top_line = (redact(top_line), n)
    w.git = git_sub.most_common(5)
    cats: Counter[str] = Counter()
    for p, n in progs.items():
        if p in CATEGORIES:
            cats[CATEGORIES[p]] += n
    w.categories = cats.most_common()
    w.typos = [(t, TYPOS[t], n) for t, n in typo_hits.most_common(5)]
    w.typo_total = sum(typo_hits.values())

    if timed:
        w.has_time = True
        per_day = Counter(c.when.date() for c in timed)
        w.active_days = len(per_day)
        w.busiest_day, w.busiest_day_count = max(per_day.items(), key=lambda kv: (kv[1], kv[0]))
        for c in timed:
            w.by_hour[c.when.hour] += 1
        w.peak_hour = w.by_hour.index(max(w.by_hour))
        w.night_share = sum(w.by_hour[h] for h in (22, 23, 0, 1, 2, 3, 4)) / len(timed)
        w.longest_session_min = longest_session(sorted(c.when for c in timed))

    w.persona = persona(w)
    return w


def longest_session(times: list[datetime], gap: timedelta = timedelta(minutes=30)) -> int:
    if not times:
        return 0
    best = 0
    start = prev = times[0]
    for t in times[1:]:
        if t - prev > gap:
            start = t
        prev = t
        best = max(best, int((t - start).total_seconds() // 60))
    return best


def persona(w: Wrapped) -> tuple[str, str]:
    if w.has_time and w.night_share >= 0.3:
        return ("The Night Shell", f"{w.night_share:.0%} of your commands ran between 10pm and 5am.")
    if w.commands and w.typo_total / w.commands >= 0.02:
        return ("The Speed Typist", f"{w.typo_total} typos. You type faster than you spell.")
    if w.categories:
        total = sum(n for _, n in w.categories)
        cat, n = w.categories[0]
        if cat == "navigation" and len(w.categories) > 1 and n / total < 0.5:
            cat = w.categories[1][0]  # everyone cd's; prefer a more telling trait unless it's extreme
        if cat in PERSONAS:
            return PERSONAS[cat]
    return ("The Generalist", "A little bit of everything.")
