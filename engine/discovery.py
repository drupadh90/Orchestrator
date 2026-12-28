"""Fast workspace response with background probes posted back onto the SQLite thread."""
import hashlib
import json
import threading
import time
import uuid

from engine import agents, registry

TTL = 900


def fingerprint(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


class Discovery:
    def load_adapters(self):
        custom, errors = registry.load(self.root / "adapters", True,
                                       set(agents.BUILTINS) | set(self.get("agents", {})))
        self.manifests = agents.BUILTINS | custom
        self.adapter_errors = agents.ERRORS + errors
        self.catalog_revision = fingerprint(self.manifests)
        self.scan_id = None
        self.install_plans = {}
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
            if self.list_runs(active=True):
                raise ValueError("Finish or stop active runs before reloading manifests")
            self.load_adapters()
        cache = self.get("catalogV2", {})
        rows = cache.get("rows") if cache.get("revision") == self.catalog_revision else None
        if self.scan_id or (not refresh and rows is not None and 0 <= time.time() - cache["time"] < TTL):
            return rows
        ticket = self.scan_id = uuid.uuid4().hex
        items = self.manifests if self.custom else None

        desktop = getattr(self, "fast_discovery", False)
        background = self.post and (desktop or not refresh)
        manifests = self.manifests

        def scan():
            start = time.monotonic()
            try:
                if desktop and not refresh:
                    found = agents.paths_only(manifests)
                else:
                    found = agents.detect(items) if items is not None else agents.detect()
            except Exception:
                found = None

            def done():
                if self.scan_id != ticket:
                    return
                self.scan_id = None
                if found is None:
                    self.adapter_errors.append("Detection failed. Check PATH and rescan.")
                self.put("catalogV2", dict(rows=found or [], time=time.time(), revision=self.catalog_revision))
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
                path = agents.resolve(override["template"])
                rows[key].update(path=path, status="detected" if path else "not installed",
                                 version=None, error=None, install=[])
            rows[key] = rows.get(key, {}) | override
        for i, message in enumerate(self.adapter_errors):
            key = f"!invalid-{i}"
            rows[key] = dict(id=key, name="Adapter error", type="custom", status="error",
                             error=message, path=None, url="", version=None, template="")
        connected = self.get("connected", {})
        result = []
        for key, row in rows.items():
            profile = self.manifests.get(key, {})
            if profile.get("register") and row.get("template") == profile["template"]:
                row = dict(row, register=profile["register"], remoteAction=True)
            if row.get("type") == "api":
                from engine.remote import enrich
                row = enrich(row)
            valid = row["status"] not in ("needs login", "not installed", "error")
            result.append(dict(row, env=row.get("env", {}), connected=valid and connected.get(key, False)))
        return result

    def installation(self, method, params):
        key = params["id"]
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
