"""Fast workspace response with background probes posted back onto the SQLite thread."""
import hashlib
import json
import threading
import time
import uuid

from engine import agents, registry, managed
from concurrent.futures import Future
import subprocess

TTL = 900
SCAN_ERROR = "Detection failed. Check PATH and rescan."


def fingerprint(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


class Discovery:
    def load_adapters(self):
        custom, errors = registry.load(self.root / "adapters", True,
                                       set(agents.BUILTINS) | set(self.get("agents", {})))
        self.manifests = agents.BUILTINS | custom
        self.adapter_errors = agents.ERRORS + errors
        # Existing workspaces predate executable bindings. Require a fresh
        # connection check for these tools before trusting another PATH lookup.
        if not self.get("boundConnections"):
            old = self.get("connected", {})
            for key in agents.runnable(self.manifests):
                old.pop(key["id"], None)
            self.put("connected", old)
            self.put("boundConnections", True)
        self.catalog_revision = fingerprint(self.manifests)
        self.scan_id = None
        self.manual_scan = False
        self.install_plans = {}
        self.preview_receipt = None
        self.custom = bool(custom)
        # A replacement manifest must be tested again before it joins @all.
        previous = self.get("adapterSignatures", {})
        signatures = {k: fingerprint({x: v for x, v in m.items() if x not in
                      ("status", "notes", "checked", "source")}) for k, m in self.manifests.items()}
        if previous != signatures:
            current = self.get("connected", {})
            for key in previous.keys() | custom.keys():
                if previous.get(key) != signatures.get(key):
                    current.pop(key, None)
            self.put("connected", current)
            self.put("adapterSignatures", signatures)

    def discover(self, refresh=False):
        if refresh:
            if self.scan_id and self.manual_scan:
                return None
            if self.list_runs(active=True):
                raise ValueError("Finish or stop active runs before reloading manifests")
            self.load_adapters()
            self.put("catalogV2", {})
        cache = self.get("catalogV2", {})
        rows = cache.get("rows") if cache.get("revision") == self.catalog_revision else None
        ttl = 2 if cache.get("failed") else TTL
        if self.scan_id or (not refresh and rows is not None and 0 <= time.time() - cache["time"] < ttl):
            return rows
        ticket = self.scan_id = uuid.uuid4().hex
        self.manual_scan = bool(refresh)
        items = self.manifests if self.custom else None

        desktop = getattr(self, "fast_discovery", False)
        background = self.post and (desktop or not refresh)
        manifests = self.manifests

        def scan():
            start = time.monotonic()
            try:
                if desktop and not refresh:
                    found = agents.paths_only(manifests)
                    # A cheap PATH refresh is not proof of product identity.
                    # Never convert a failed probe into a usable connection.
                    known = {row["id"]: row for row in rows or []}
                    for item in found:
                        previous = known.get(item["id"])
                        if previous and previous.get("path") == item.get("path") and previous.get("status") in ("error", "needs login"):
                            item.update(status=previous["status"], error=previous.get("error"))
                else:
                    found = agents.detect(items) if items is not None else agents.detect()
            except Exception:
                found = None

            def done():
                if self.scan_id != ticket:
                    return
                self.scan_id = None
                self.adapter_errors = list(dict.fromkeys(e for e in self.adapter_errors if e != SCAN_ERROR))
                if found is None:
                    self.adapter_errors.append(SCAN_ERROR)
                failed = found is None or any(row["status"] == "error" for row in found)
                self.put("catalogV2", dict(rows=found or [], time=time.time(), failed=failed,
                                           revision=self.catalog_revision))
                self.emit("profile.detection", {"ms": round((time.monotonic() - start) * 1000)})
                self.emit("changed", {})
            if background:
                self.post(done)
            else:
                done()
            return found

        if background:
            threading.Thread(target=scan, daemon=True, name="agent-discovery").start()
        else:
            rows = scan()
        return rows

    def catalog(self, refresh=False):
        if refresh:
            self.discover(True)
        cache = self.get("catalogV2", {})
        valid = cache.get("revision") == self.catalog_revision
        found = cache.get("rows") if valid else None
        if found is None:
            found = [agents.entry(m) for m in agents.runnable(self.manifests)]
        rows = {a["id"]: a for a in found}
        for key, item in self.manifests.items():
            if item.get("endpoint") and not item.get("preset") and item["status"] != "unsupported":
                from engine.remote import manifest_record
                rows[key] = manifest_record(item)
        for key, override in self.get("agents", {}).items():
            if override.get("type", "cli") == "cli" and key not in rows:
                continue
            if override.get("type", "cli") == "cli" and override.get("template") != rows[key].get("template"):
                try:
                    agents.validate(override["template"], agent_id=key)
                    path = agents.resolve(override["template"])
                    rows[key].update(path=path, status="detected" if path else "not installed",
                                     version=None, error=None, install=[])
                except (KeyError, TypeError, ValueError) as exc:
                    rows[key].update(path=None, status="error", error=str(exc), version=None)
                    continue
            rows[key] = rows.get(key, {}) | override
        path = managed.path_for(self.root)
        installed = path.parent.exists()
        if installed and "codex" in agents.BUILTINS:
            rows["codex"] = agents.entry(agents.BUILTINS["codex"]) | dict(
                path=str(path), status="detected", version="Managed " + managed.VERSION)
            try:
                managed._owned(path.parent)
                if not path.is_file():
                    raise ValueError("Managed Codex is missing. Choose Repair.")
            except (OSError, ValueError) as exc:
                rows["codex"].update(status="error", error=str(exc))
        if getattr(self, "manage_busy", False) and "codex" in rows:
            rows["codex"].update(status="scanning", error="Wait for the managed Codex operation to finish.")
        for i, message in enumerate(self.adapter_errors):
            key = f"!invalid-{i}"
            rows[key] = dict(id=key, name="Adapter error", type="custom", status="error",
                             error=message, path=None, url="", version=None, template="")
        connected = self.get("connected", {})
        bindings = self.get("connectionFiles", {})
        result = []
        for key, row in rows.items():
            profile = self.manifests.get(key, {})
            if profile.get("register") and row.get("template") == profile["template"]:
                row = dict(row, register=profile["register"], remoteAction=True)
            if row.get("type") == "api":
                from engine.remote import enrich
                row = enrich(row)
            valid = row["status"] not in ("needs login", "not installed", "error")
            is_managed = key == "codex" and installed
            ready = valid and bool(connected.get(key))
            if key == "codex" and not is_managed and self.get("verifiedCodex"):
                # A removed managed installation cannot transfer trust to a PATH tool.
                ready = False
            if ready and not is_managed and key in bindings:
                ready = (row.get("status") == "detected" and
                         agents.executable_stamp(row.get("path")) == bindings[key])
            verified = (key in ("codex", "agy") and profile.get("status") == "tested-live"
                        and profile.get("template") == row.get("template"))
            if key == "claude":
                identity = [row.get("path"), row.get("version"), row.get("template")]
                verified = self.get("verifiedClaude") == identity and row.get("template") == profile["template"]
            if is_managed:
                ready = ready and not getattr(self, "manage_busy", False) and self.get("verifiedCodex") == managed.TREE
                verified = verified and ready
            if row.get("provider"):
                for preset in agents.BUILTINS.values():
                    if preset.get("provider") == row["provider"] and preset.get("preset"):
                        profile = preset
                        break
            result.append(dict(row, env=row.get("env", {}), connected=ready, managed=is_managed,
                               verification=profile.get("status", "untested"),
                               limitations=profile.get("notes", "User-configured. Test this connection before use."),
                               editVerified=ready and verified))
        return result

    def _work(self, operation, complete):
        if getattr(self, "connect_busy", False):
            raise ValueError("A connection check or installation is already running")
        self.connect_busy = True
        future = Future()

        def worker():
            result = error = None
            try:
                result = operation()
            except subprocess.TimeoutExpired:
                error = ValueError("Operation timed out. Check login and network access, then retry.")
            except OSError as exc:
                error = ValueError(f"Tool operation failed ({exc.errno}). Check network, disk space and file locks.")
            except ValueError as exc:
                error = exc
            except Exception:
                error = ValueError("Could not complete the operation. Check the service and retry.")

            def finish():
                self.connect_busy = False
                try:
                    complete(result)
                    if error is not None:
                        raise error
                    future.set_result(result)
                except Exception as exc:
                    future.set_exception(exc)
            if self.post:
                self.post(finish)
            else:
                finish()
        if not self.post:
            worker()
            return future.result()
        try:
            threading.Thread(target=worker, name="agent-connect", daemon=True).start()
        except Exception:
            self.connect_busy = self.manage_busy = False
            raise
        return future

    def confirm_preview(self, params):
        # One use, bound to the endpoint, provider and secret actually tested.
        # Retain neither the key nor responses from the service in preferences.
        ticket, self.preview_receipt = self.preview_receipt, None
        row = self.agent(params["id"])
        if (not ticket or ticket[0] != params.get("token") or time.monotonic() - ticket[2] > 300
                or row.get("type") != "api" or row.get("fileProposal")
                or ticket[1] != fingerprint([row["provider"], row["model"], params.get("key", "")])):
            raise ValueError("Saved. Test the saved connection again to confirm access.")
        self.put("connected", self.get("connected", {}) | {row["id"]: True})
        self.emit("changed", {})
        return True

    def installation(self, method, params):
        action = params.get("action")
        if method == "agent.plan" and action in ("model-list", "model-test"):
            from engine.providers import preview
            def remember(result):
                if result and action == "model-test":
                    result["token"] = uuid.uuid4().hex
                    scope = [params["provider"], params["model"].strip(), params.get("key", "")]
                    self.preview_receipt = result["token"], fingerprint(scope), time.monotonic()
            return self._work(lambda: preview(params), remember)
        if method == "agent.plan" and action == "confirm-preview":
            return self.confirm_preview(params)
        key = params["id"]
        if action is not None:
            if key != "codex" or key not in agents.BUILTINS:
                raise ValueError("Managed installation is currently available for Codex on Windows x64.")
            if self.list_runs(active=True) or getattr(self, "connect_busy", False):
                raise ValueError("Finish running tasks before managing Codex.")
            root = self.root
            plan = managed.plan(root, action)
            if method == "agent.plan":
                token = uuid.uuid4().hex
                self.install_plans[key] = (token, plan, time.monotonic())
                return dict(plan, token=token)
            previous = self.install_plans.pop(key, None)
            if (params.get("confirmed") is not True or not previous or previous[0] != params.get("token")
                    or previous[1] != plan or time.monotonic() - previous[2] > 120):
                raise ValueError("Review and confirm the current operation first")
            self.manage_busy = True
            self.put("verifiedCodex", None)
            self.put("connected", self.get("connected", {}) | {key: False})

            def complete(result):
                self.manage_busy = False
                if self.root == root and result and result.get("verified"):
                    self.put("verifiedCodex", managed.TREE)
                    self.put("connected", self.get("connected", {}) | {key: True})
                self.emit("changed", {})
            return self._work(lambda: managed.perform(root, action), complete)

        item = agents.BUILTINS.get(key)
        if (not item or self.agent(key)["status"] != "not installed" or not item["install"]
                or agents.locate(item["detect"])):
            raise ValueError("No unattended install command is available. Use the official instructions.")
        cmd = agents.install_command(item)
        if method == "agent.plan":
            token = uuid.uuid4().hex
            self.install_plans[key] = (token, cmd, time.monotonic())
            return dict(token=token, command=item["install"], executable=cmd[0], url=item["installUrl"])
        plan = self.install_plans.pop(key, None)
        if (not plan or params.get("confirmed") is not True or plan[0] != params.get("token")
                or plan[1] != cmd or time.monotonic() - plan[2] > 120):
            raise ValueError("Review and confirm the current installation command first")
        run = self.create_run(key, "Install " + item["name"])
        run.update(install=True, command=cmd)
        self.store(run)
        self.dispatch()
        return self.run(run["id"])
