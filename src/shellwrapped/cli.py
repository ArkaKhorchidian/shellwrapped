"""shellwrapped: Spotify Wrapped for your shell history."""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import __version__, card
from .history import history_files, load
from .show import Story
from .stats import Wrapped, compute

ACCENT = "#ff6b57"


def clock(h: int) -> str:
    return f"{(h % 12) or 12} {'am' if h < 12 else 'pm'}"


def story(w: Wrapped, s: Story, label: str) -> None:
    s.words("shellwrapped", f"Your {label} in the terminal", "Let's see what your shell remembers.", hold=1.8)
    s.number("commands run", w.commands, f"{w.unique:,} of them unique")
    s.bars("your top commands", w.top[:6], f"{w.top[0][0]} alone: {w.top[0][1]:,} times" if w.top else "")
    if w.top_line:
        s.words("your most-repeated command", w.top_line[0], f"{w.top_line[1]:,} times. Maybe it deserves an alias?")
    if w.git:
        s.bars("git, your way", w.git, f"{w.git[0][1]:,} × git {w.git[0][0]}")
    if w.typos:
        typed, meant, n = w.typos[0]
        s.number(f"times you typed '{typed}' instead of '{meant}'", n,
                 f"{w.typo_total:,} typos in total. Your fingers are faster than your spelling.")
    if w.has_time and w.peak_hour is not None:
        s.words("your terminal's rush hour", clock(w.peak_hour),
                f"{w.night_share:.0%} of your commands ran between 10pm and 5am")
        if w.longest_session_min >= 30:
            s.number("minutes in your longest session", w.longest_session_min,
                     f"Busiest day: {w.busiest_day:%B} {w.busiest_day.day} with {w.busiest_day_count:,} commands")
    facts = []
    if w.sudo:
        facts.append(f"sudo × {w.sudo:,}" + (f"  (sudo !! × {w.sudo_bang})" if w.sudo_bang else ""))
    if w.cd_ls:
        facts.append(f"cd then immediately ls × {w.cd_ls:,}")
    if w.force_push:
        facts.append(f"git push --force × {w.force_push:,}")
    if w.rm_rf:
        facts.append(f"rm -rf × {w.rm_rf:,}")
    if w.clears:
        facts.append(f"clear × {w.clears:,}")
    if facts:
        s.words("habits", "  ·  ".join(facts[:3]), "No judgement.")
    s.words("your terminal personality", w.persona[0], w.persona[1], hold=3.0)


def summary(w: Wrapped, label: str) -> Panel:
    t = Table.grid(padding=(0, 3))
    t.add_column(style="#a09cbe", justify="right")
    t.add_column(style="bold #f5f3ff")
    t.add_row("commands", f"{w.commands:,}  [#a09cbe]({w.unique:,} unique)[/]")
    if w.top:
        t.add_row("top commands", "  ".join(f"{p} [#a09cbe]{n:,}[/]" for p, n in w.top[:5]))
    if w.git:
        t.add_row("git", "  ".join(f"{g} [#a09cbe]{n:,}[/]" for g, n in w.git[:4]))
    if w.top_line:
        t.add_row("most repeated", f"{w.top_line[0]}  [#a09cbe]×{w.top_line[1]:,}[/]")
    if w.typos:
        t.add_row("typos", ", ".join(f"{a}→{b} ×{n}" for a, b, n in w.typos[:3]) + f"  [#a09cbe]({w.typo_total} total)[/]")
    if w.has_time and w.peak_hour is not None:
        t.add_row("peak hour", f"{clock(w.peak_hour)}  [#a09cbe]{w.night_share:.0%} after 10pm · "
                               f"{w.active_days} active days · longest session {w.longest_session_min} min[/]")
    t.add_row("longest command", f"{w.longest:,} characters")
    t.add_row("persona", f"[{ACCENT}]{w.persona[0]}[/]  [#a09cbe]{w.persona[1]}[/]")
    return Panel(t, title=f"[bold {ACCENT}]shellwrapped[/] [#a09cbe]{label}[/]", title_align="left",
                 border_style=ACCENT, padding=(1, 2))


def make_card(w: Wrapped, label: str, path: Path) -> Path:
    top = w.top[0] if w.top else ("-", 0)
    stats = [("commands", f"{w.commands:,}"), (f"× {top[0]}", f"{top[1]:,}")]
    stats.append(("typos", f"{w.typo_total:,}") if w.typos else ("unique commands", f"{w.unique:,}"))
    stats.append(("peak hour", clock(w.peak_hour)) if w.has_time and w.peak_hour is not None
                 else ("longest command", f"{w.longest:,} ch"))
    return card.render(path, brand="shellwrapped", year_label=label, persona=w.persona[0], tagline=w.persona[1],
                       stats=stats, bars=w.top[:5], bars_title="top commands", footer="uvx shellwrapped")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="shellwrapped", description="Spotify Wrapped for your shell history.")
    p.add_argument("--year", type=int, default=date.today().year, help="year to wrap (default: this year)")
    p.add_argument("--all-time", action="store_true", help="use your whole history, not just one year")
    p.add_argument("--file", type=Path, action="append", help="history file to read (repeatable)")
    p.add_argument("--shell", choices=["zsh", "bash", "fish", "powershell"], help="format of --file")
    p.add_argument("--no-anim", action="store_true", help="skip the animation, just print the summary")
    p.add_argument("--speed", type=float, default=1.0, help="animation speed multiplier")
    p.add_argument("--card", type=Path, help="where to save the share card (default: ./shellwrapped-<year>.png)")
    p.add_argument("--no-card", action="store_true", help="don't write a share card")
    p.add_argument("--version", action="version", version=f"shellwrapped {__version__}")
    a = p.parse_args(argv)
    console = Console()

    files = [(f, a.shell or ("zsh" if "zsh" in f.name else "bash")) for f in a.file] if a.file else history_files()
    if not files:
        console.print("No shell history found. Point me at one with --file ~/.zsh_history")
        return 1
    commands = load(files)
    timed = any(c.when for c in commands)
    year = None if a.all_time or not timed else a.year
    w = compute(commands, year)
    if w.commands == 0:
        console.print(f"No commands found for {a.year}. Try --all-time.")
        return 1
    label = str(year) if year else "all time"

    if not a.no_anim and console.is_terminal:
        try:
            story(w, Story(console, ACCENT, a.speed), label)
        except KeyboardInterrupt:
            pass
    console.print(summary(w, label))
    if not timed:
        console.print("[#a09cbe]Your history has no timestamps, so this covers everything it remembers. For "
                      "per-year stats next time: `setopt EXTENDED_HISTORY` (zsh) or `export HISTTIMEFORMAT='%F %T '`"
                      " (bash).[/]")
    if not a.no_card:
        out = a.card or Path(f"shellwrapped-{label.replace(' ', '-')}.png")
        try:
            make_card(w, label, out)
            console.print(f"\n[bold {ACCENT}]Share card saved:[/] {out}  [#a09cbe](no commands or paths on it, "
                          f"just counts and program names)[/]")
        except OSError as e:
            console.print(f"[#a09cbe]Couldn't save the share card: {e}[/]")
    return 0


def run() -> None:
    sys.exit(main())


if __name__ == "__main__":
    run()
