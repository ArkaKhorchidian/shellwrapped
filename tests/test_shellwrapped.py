from datetime import datetime

from PIL import Image

from fake_history import generate
from shellwrapped.cli import main
from shellwrapped.history import parse_bash, parse_fish, parse_powershell, parse_zsh, unmetafy
from shellwrapped.stats import compute, longest_session, programs, redact


def ts(s):
    return int(datetime.fromisoformat(s).timestamp())


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------
def test_zsh_extended_multiline_and_plain():
    raw = (f": {ts('2026-03-01T10:00:00')}:0;git status\n"
           f": {ts('2026-03-01T10:01:00')}:0;docker run \\\n  -it \\\n  alpine\n"
           "ls -la\n").encode()
    cmds = parse_zsh(raw)
    assert [c.text for c in cmds] == ["git status", "docker run \\\n  -it \\\n  alpine", "ls -la"]
    assert cmds[0].when == datetime(2026, 3, 1, 10, 0) and cmds[2].when is None


def test_zsh_metafied_bytes():
    # "café" with é = c3 a9: zsh writes 0x83 then (byte ^ 0x20) for bytes in its meta range
    assert unmetafy(b"caf\xc3\x83\x89") == b"caf\xc3\xa9"
    assert parse_zsh(b": 1767225600:0;echo caf\xc3\x83\x89\n")[0].text == "echo café"


def test_bash_with_and_without_timestamps():
    raw = f"#{ts('2026-05-01T09:00:00')}\nmake build\nls\n".encode()
    a, b = parse_bash(raw)
    assert (a.text, a.when) == ("make build", datetime(2026, 5, 1, 9, 0)) and b.when is None


def test_fish():
    raw = f"- cmd: git push\n  when: {ts('2026-02-02T22:30:00')}\n- cmd: echo a\\nb\n  when: 1\n".encode()
    cmds = parse_fish(raw)
    assert cmds[0].text == "git push" and cmds[0].when.hour == 22 and cmds[1].text == "echo a\nb"


def test_powershell_continuations():
    cmds = parse_powershell("﻿Get-ChildItem `\n  -Recurse\nls\n".encode("utf-8"))
    assert [c.text for c in cmds] == ["Get-ChildItem `\n  -Recurse", "ls"]


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------
def test_programs_unwraps_pipes_sudo_and_env():
    assert programs("sudo -E apt update && FOO=1 make test | tee log; env X=1 time python3 a.py") == \
        ["apt", "make", "tee", "python3"]
    assert programs("/usr/local/bin/node server.js") == ["node"]
    assert programs("echo 'unterminated") == ["echo"]


def test_compute_on_a_generated_year():
    cmds = parse_zsh(generate(3000, 2026, seed=3))
    w = compute(cmds, 2026)
    assert w.commands == len(cmds) and w.has_time and w.top[0][0] == "git"
    assert dict(w.git)["status"] > dict(w.git)["push"]
    typos = {t for t, _, _ in w.typos}
    assert "gti" in typos and "cd.." not in typos  # "cd .." with a space is not a typo
    assert w.sudo_bang > 0 and w.rm_rf > 0 and w.force_push > 0
    assert 0 <= w.night_share <= 1 and w.persona[0]
    # year filter drops everything when there is no data for that year
    assert compute(cmds, 2019).commands == 0


def test_no_timestamps_means_all_time():
    w = compute(parse_bash(b"git status\nls\ngti push\n"), 2026)
    assert w.commands == 3 and not w.has_time and w.year is None and w.typo_total == 1


def test_longest_session():
    t = [datetime(2026, 1, 1, 9, m) for m in (0, 10, 20)] + [datetime(2026, 1, 1, 12, 0)]
    assert longest_session(t) == 20


def test_redact_hides_tokens():
    cmd = ("curl -H 'Authorization: Bearer abcDEF1234567890ghiJKL0987' "
           "postgres://u:Sup3rS3cretPass@db/x API_KEY=zz9")
    out = redact(cmd)
    assert "abcDEF1234567890ghiJKL0987" not in out and "Sup3rS3cretPass" not in out and "zz9" not in out
    assert redact("git status") == "git status"


# ---------------------------------------------------------------------------
# CLI + card
# ---------------------------------------------------------------------------
def test_cli_writes_card(tmp_path, capsys):
    hist = tmp_path / "zsh_history"
    hist.write_bytes(generate(2000, 2026, seed=9))
    card = tmp_path / "card.png"
    assert main(["--file", str(hist), "--year", "2026", "--no-anim", "--card", str(card)]) == 0
    out = capsys.readouterr().out
    assert "shellwrapped" in out and "git" in out
    img = Image.open(card)
    assert img.size == (1200, 675)


def test_cli_missing_year_is_friendly(tmp_path, capsys):
    hist = tmp_path / "zsh_history"
    hist.write_bytes(generate(200, 2026, seed=2))
    assert main(["--file", str(hist), "--year", "2001", "--no-anim", "--no-card"]) == 1
    assert "--all-time" in capsys.readouterr().out


def test_cli_file_format_detected_without_shell_flag(tmp_path, capsys):
    # --file without --shell used to assume bash unless the name contained "zsh",
    # so fish history and zsh files like ~/.zhistory were parsed line by line.
    from shellwrapped.history import detect_shell
    fish = tmp_path / "fish_history"
    fish.write_text(f"- cmd: git status\n  when: {ts('2026-03-01T10:00:00')}\n- cmd: ls\n  when: {ts('2026-03-01T10:01:00')}\n")
    zsh = tmp_path / ".zhistory"
    zsh.write_text(f": {ts('2026-03-01T10:00:00')}:0;git status\n")
    bash = tmp_path / "history.txt"
    bash.write_text("git status\nls\n")
    plain_zsh = tmp_path / ".histfile"
    plain_zsh.write_text("git status\n")
    assert detect_shell(fish) == "fish"
    assert detect_shell(zsh) == "zsh"
    assert detect_shell(bash) == "bash"
    assert detect_shell(plain_zsh) == "zsh"
    assert main(["--file", str(fish), "--file", str(zsh), "--year", "2026", "--no-anim", "--no-card"]) == 0
    out = capsys.readouterr().out
    assert "2026" in out and "peak hour" in out  # timestamps were understood
    assert "cmd:" not in out and ":0;" not in out
