"""Generate a realistic year of zsh history (extended format) for tests and demos."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

WEIGHTED = [
    ("git status", 14), ("git add -A", 6), ("git commit -m 'wip'", 5), ("git push", 4), ("git pull", 4),
    ("git checkout -b feature/{w}", 2), ("git diff", 4), ("git log --oneline", 2), ("git push --force-with-lease", 1),
    ("ls", 10), ("ls -la", 4), ("cd ~/code/{w}", 8), ("cd ..", 4), ("clear", 4), ("npm run dev", 6), ("npm install", 3),
    ("npm test", 2), ("python3 manage.py runserver", 3), ("pytest -x", 3), ("docker compose up -d", 3),
    ("docker ps", 2), ("kubectl get pods", 1), ("code .", 4), ("nvim README.md", 2), ("brew upgrade", 1),
    ("ssh dev-box", 1), ("cat package.json | jq .scripts", 1), ("grep -rn TODO src | wc -l", 1),
    ("sudo !!", 1), ("rm -rf node_modules", 1), ("gti status", 2), ("sl", 1), ("claer", 1), ("pyhton3 -V", 1),
]
WORDS = ["api", "web", "dashboard", "infra", "cli", "auth", "billing"]


def generate(n: int = 6000, year: int = 2026, seed: int = 1) -> bytes:
    r = random.Random(seed)
    cmds, weights = zip(*WEIGHTED)
    t = datetime(year, 1, 2, 9, 0)
    lines = []
    while len(lines) < n:
        # sessions: bursts of commands, long gaps between them, plenty of late nights
        t += timedelta(hours=r.choice([10, 12, 14, 20, 22, 26, 30]) + r.random() * 4)
        if r.random() < 0.35:
            t = t.replace(hour=r.choice([22, 23, 0, 1]))
        for _ in range(r.randint(10, 90)):
            t += timedelta(seconds=r.randint(5, 240))
            cmd = r.choices(cmds, weights)[0].format(w=r.choice(WORDS))
            lines.append(f": {int(t.timestamp())}:0;{cmd}")
        if t.year > year:
            break
    lines.append(": %d:0;docker run --rm -it \\\n  -v $PWD:/app \\\n  node:22 bash" % int(t.timestamp()))
    return ("\n".join(l for l in lines) + "\n").encode()


if __name__ == "__main__":
    import sys
    open(sys.argv[1], "wb").write(generate())
