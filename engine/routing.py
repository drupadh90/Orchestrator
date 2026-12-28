"""Deterministic command routing. Connection and approval checks belong to the queue."""
import re
from difflib import get_close_matches


# A product name may begin with an installed coding agent's exact ID.
# Never interpret the remainder of "Claude Duet" or "Grok Bot" as code work.
BOT_NAME = r"(?<![\w-])(?:grok(?:[ \t]+|-)?bot|claude(?:[ \t]+|-)?duet|chatgpt(?:[ \t]+|-)?dots?)(?![\w-])"


def bot_id(word):
    compact = re.sub(r"[-\s@]", "", word.casefold())
    return {"grokbot": "grok-bot", "claudeduet": "claude-duet",
            "chatgptdot": "chatgpt-dots", "chatgptdots": "chatgpt-dots"}.get(compact)


def _bot_request(text, agents):
    match = re.match(r"(?:(?:please\s+)?(?:ask|tell|get|have|use)\s+@?|@)("
                     + BOT_NAME + r")(?:[:,]\s*|\s+|$)", text, re.I)
    if not match:
        return None
    key = bot_id(match[1])
    if key == "claude-duet":
        raise ValueError(f"{match[1]} has no verified direct task interface. Use its own app.")
    destinations = [a["id"] for a in agents if a.get("provider") == key]
    if not destinations:
        if key == "chatgpt-dots":
            raise ValueError("Configure the ChatGPT Dots MCP Events bridge in Agents.")
        raise ValueError("Add a Grok Bot routine webhook in Agents. Grok Build is a separate coding CLI.")
    if len(destinations) > 1:
        if match[1].casefold() in destinations:
            return _task(match[1].casefold(), text[match.end():])
        raise ValueError(f"Multiple {match[1]} connections. Use a unique @id.")
    task = text[match.end():]
    if not text.startswith("@"):
        task = re.sub(r"^to(?:\s+|$)", "", task, flags=re.I)
    return _task(destinations[0], task)


def _aliases(agents):
    # Stable IDs win over display names. A duplicated alias must never silently
    # dispatch a run to the first matching agent in the catalog.
    ids = {agent["id"].casefold(): agent["id"] for agent in agents}
    ids["all"] = "all"
    aliases = {}
    for agent in agents:
        for name in (agent["name"], *agent.get("aliases", [])):
            name = " ".join(name.casefold().split())
            for alias in (name, name.replace(" ", "-"), name.replace(" ", "")):
                if alias:
                    previous = aliases.setdefault(alias, agent["id"])
                    if previous != agent["id"]:
                        aliases[alias] = None
    return aliases | ids


def _lookup(name, names):
    key = " ".join(name.casefold().removeprefix("@").split())
    if key not in names:
        matches = get_close_matches(key, sorted({v for v in names.values() if v and v != "all"}), 3, 0.35)
        hint = " Closest matches: " + ", ".join("@" + v for v in matches) if matches else " Check Agents."
        raise ValueError(f"Unknown agent @{key}." + hint)
    if names[key] is None:
        raise ValueError(f"Multiple agents match {name}. Use an exact @id.")
    return names[key]


def _task(agent, task):
    if not task.strip():
        raise ValueError("Enter a task after the agent name")
    return dict(kind="task", agent=agent, task=task.strip())


def _summary(text, names):
    """Match report requests as a whole, so 'summarise src/foo.py' stays a task."""
    query = " ".join(text.casefold().replace("’", "'").split()).rstrip("?.!")
    query = query.removeprefix("please ")
    today = bool(re.search(r"\btoday(?:'s)?\b", query))
    query = re.sub(r"^today,? | (?:from |for )?today$", "", query)
    query = re.sub(r"\btoday's ", "", query)
    match = re.fullmatch(r"what did (.+?) report", query)
    if match:
        target = match[1]
    else:
        query = re.sub(r"^(?:show(?: me)?|give me|list) ", "", query)
        summary = re.match(r"^(?:summari[sz]e|(?:a )?summary)\b", query)
        if summary:
            query = query[summary.end():].strip().removeprefix("of ")
        match = re.fullmatch(r"(?:(.+?) )?(?:agents? )?reports?(?: (?:from|for|by) (.+))?", query)
        if match:
            if match[1] and match[2] and match[1] not in ("all", "the", "my"):
                return None
            target = match[2] or match[1] or ""
        elif summary:
            target = query.removeprefix("for ")
        else:
            return None
    target = target.removesuffix("'s").removeprefix("the ")
    if target in ("", "all", "the", "my", "all the", "agent", "all agents",
                  "all the agents", "all agent", "all the agent", "everyone"):
        agent = ""
    elif target.startswith("@") or target in names:
        agent = _lookup(target, names)
        if agent == "all":
            agent = ""
    else:
        return None
    return dict(kind="summary", agent=agent, today=today)


def route(text: str, agents: list[dict]) -> dict:
    if not isinstance(text, str) or not text.strip() or "\0" in text:
        raise ValueError("Enter a nonempty message without NUL characters")
    text = text.strip()
    names = _aliases(agents)
    bot = _bot_request(text, agents)
    if bot:
        return bot
    # Routing verbs and direct mentions take precedence over report keywords.
    if text.startswith("@"):
        # In "@grok build a site", build is a verb, even though the agent's
        # display name is Grok Build. Prefer exact IDs over longer aliases.
        token = re.match(r"@([^\s:,]+)(?:[:,]\s*|\s+|$)", text)
        if token and token[1].casefold() in names.values():
            agent = _lookup(token[1], names)
            # A full display name as printed in Agents is also addressable.
            # Do not strip a task verb in "@grok build" or "@claude code".
            for row in agents:
                if row["id"] == agent and " " in row["name"]:
                    label = "@" + re.escape(row["name"]) + r"(?:[:,]\s*|\s+|$)"
                    match = re.match(label, text)
                    if match:
                        return _task(agent, text[match.end():])
            return _task(agent, text[token.end():])
        for name in sorted(names, key=len, reverse=True):
            pattern = re.escape(name).replace(r"\ ", r"[ \t]+")
            match = re.match(r"@" + pattern + r"(?:[:,]\s*|\s+|$)", text, re.I)
            if match:
                return _task(_lookup(name, names), text[match.end():])
        _lookup(text.split()[0], names)
        raise ValueError("Enter a task after the agent name")
    command = re.match(r"(?:please\s+)?(?:tell|ask)\s+(.+?)\s+to(?:\s+|$)", text, re.I)
    if command:
        target = " ".join(command[1].casefold().split())
        if target.startswith("@") or target in names:
            return _task(_lookup(target, names), text[command.end():])
        if len(target.split()) == 1:
            _lookup(target, names)
    request = re.match(r"(?:please\s+)?ask\s+(.+)$", text, re.I | re.S)
    if request:
        words = request[1].removeprefix("@")
        for name in sorted(names, key=len, reverse=True):
            match = re.match(re.escape(name) + r"(?:[:,]\s*|\s+|$)", words, re.I)
            if match:
                return _task(_lookup(name, names), words[match.end():])
        _lookup(words.split()[0], names)
    # "What did Grok report? Summarise all agent reports from today" ends
    # with an explicit request for the wider digest.
    first, _, last = text.partition("?")
    summary = _summary(first, names)
    if summary and last.strip():
        summary = _summary(last, names)
    return summary or dict(kind="pick", task=text)
