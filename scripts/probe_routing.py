"""A fast explicit-routing smoke test with built-in IDs and display names. No CLI calls."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import agents, routing


def main():
    catalog = [agents.entry(m) for m in agents.runnable(agents.BUILTINS)]
    count = 0
    for agent in ("codex", "claude", "grok", "agy", "aider"):
        name = next(row["name"] for row in catalog if row["id"] == agent)
        for command in (f"@{agent} hello", f"ask {name} hello", f"tell {name} to hello"):
            result = routing.route(command, catalog)
            if result != dict(agent=agent, kind="task", task="hello"):
                raise SystemExit(f"{command!r} routed to {result!r}")
            count += 1
    print(f"Explicit routes: {count}/15")


if __name__ == "__main__":
    main()
