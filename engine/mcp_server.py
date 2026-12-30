"""Optional local MCP bridge. The desktop's main thread alone touches Service/SQLite."""
import hashlib
import json
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener, answer_challenge, deliver_challenge
import os
from pathlib import Path
import re
import threading
from concurrent.futures import Future

LIMIT = 128 * 1024


def connection(token):
    if os.name != "nt" or not re.fullmatch("[0-9a-fA-F]{64}", token):
        raise ValueError("Use a Windows session with a random 32-byte MCP token")
    key = bytes.fromhex(token)
    name = hashlib.sha256(key).hexdigest()
    return dict(address=r"\\.\pipe\orchestrator-" + name, family="AF_PIPE", authkey=key)


def request(token, name, arguments):
    """Helper side. Use authenticated bytes exclusively. Never deserialize pickle."""
    message = json.dumps([name, arguments], ensure_ascii=False).encode()
    if len(message) > LIMIT:
        raise ValueError("Request exceeds 128 KiB")
    with Client(**connection(token)) as pipe:
        pipe.send_bytes(message)
        if not pipe.poll(120):
            raise TimeoutError("Desktop did not reply")
        return json.loads(pipe.recv_bytes(LIMIT))


class Session:
    def __init__(self, service, project, allow):
        from engine import agents, config, projects
        self.service = service
        self.workspace = service.db
        self.project = str(config._local(project).resolve(strict=True))
        self.allowed = {item.strip() for item in allow.split(",")}
        if (not self.allowed <= agents.CATALOG.keys() or not self.current()
                or not projects._check_root(Path(self.project))):
            raise ValueError("Select an existing Git project and explicit built-in CLI IDs")
        self.runs = set()

    def current(self):
        return (self.workspace is self.service.db
                and self.service.settings()["project"] == self.project
                and self.project in self.service.get("projects", []))

    def available(self):
        from engine import agents
        overrides = self.service.get("agents", {})
        return {a["id"]: a["name"] for a in self.service.catalog()
                if a["id"] in self.allowed and a["id"] not in overrides
                and a["type"] == "cli" and a.get("kind") == "cli"
                and not a.get("remoteAction") and a["connected"] and a["status"] == "detected"
                and a["template"] == agents.CATALOG[a["id"]][1] and not a["env"]
                and a["path"] and agents.locate(agents.BUILTINS[a["id"]]["detect"]) == a["path"]}

    def call(self, name, args):
        from engine.config import SENSITIVE
        if not self.current() or not isinstance(args, dict):
            raise ValueError("MCP session unavailable")
        if name == "list-agents" and not args:
            return {"agents": [{"id": k, "name": n} for k, n in self.available().items()]}
        if name == "run-task" and set(args) == {"agent", "task"}:
            key, text = args["agent"], args["task"]
            if (not isinstance(key, str) or key not in self.available()
                    or not isinstance(text, str) or not text.strip() or SENSITIVE.search(text)
                    or len(text) > 15000 or "\0" in text or len(self.runs) >= 1024):
                raise ValueError("Invalid task or unavailable agent")
            # Pin the exact named target. No attachments, in-place flag, @all or action tokens.
            previous = self.service._plan
            try:
                result = self.service.chat({"project": self.project, "agent": key,
                                            "prompt": f"@{key} {text}"})
            finally:
                self.service._plan = previous
            if result["kind"] == "plan":
                return {"kind": "plan", "status": "approval-required",
                        "text": "No run started. Send this task in Orchestrator to review the plan."}
            if result["kind"] != "runs":
                raise ValueError("An isolated task could not be created")
            run, = result["runs"]
            self.runs.add(run["id"])
            return {"id": run["id"], "status": run["status"]}
        if name == "get-report" and set(args) == {"id"} and args["id"] in self.runs:
            run = self.service.run(args["id"])
            if run["project"] != self.project or run["agent"] not in self.allowed:
                raise ValueError("Unknown run")
            result = dict(id=run["id"], status=run["status"], agent=run["agent"])
            if run["finished"]:
                report = self.service.get_report(run["id"])
                result["duration"] = report["duration"]
                for field in ("stat", "tests", "summary"):
                    value = report[field]
                    result[field] = "[withheld]" if SENSITIVE.search(value) else value[:4096]
            return result
        raise ValueError("Unknown or unauthorized MCP operation")


def _serve(listener, session, post, key):
    slots = threading.BoundedSemaphore(8)

    def client(pipe):
        deadline = threading.Timer(12, pipe.close)
        deadline.daemon = True
        try:
            with pipe:
                deadline.start()
                deliver_challenge(pipe, key)
                answer_challenge(pipe, key)
                if not pipe.poll(10):
                    return
                payload = json.loads(pipe.recv_bytes(LIMIT))
                deadline.cancel()
                future = Future()

                def dispatch():
                    if not future.set_running_or_notify_cancel():
                        return
                    try:
                        future.set_result({"result": session.call(*payload)})
                    except Exception:
                        future.set_result({"error": "Task unavailable. Check project, permissions and run ID."})

                post(dispatch)
                try:
                    response = future.result(timeout=115)
                except TimeoutError:
                    future.cancel()
                    return
                deadline = threading.Timer(5, pipe.close)
                deadline.daemon = True
                deadline.start()
                pipe.send_bytes(json.dumps(response, ensure_ascii=False).encode())
        except (AuthenticationError, EOFError, OSError, ValueError, RecursionError):
            pass
        finally:
            deadline.cancel()
            slots.release()

    with listener:
        while True:
            pipe = listener.accept()
            if not slots.acquire(blocking=False):
                pipe.close()
                continue
            try:
                threading.Thread(target=client, args=(pipe,), daemon=True).start()
            except RuntimeError:
                slots.release()
                pipe.close()


def start(service, post, token, project, allow):
    """Enable only for an explicit, fully configured session, after the hello reply."""
    try:
        options = connection(token)
        session = Session(service, project, allow)
        key = options.pop("authkey")
        listener = Listener(**options)
    except (ValueError, OSError, RuntimeError):
        return False
    threading.Thread(target=_serve, args=(listener, session, post, key), name="mcp-pipe", daemon=True).start()
    service.emit("mcp.ready", {"active": True})
    return True
