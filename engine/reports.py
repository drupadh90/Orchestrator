"""Persisted evidence, search and confirmation gates for worktree decisions."""
import datetime as dt
import json
import math
import subprocess

from engine import digest, review
from engine.runs import tail
from engine.config import SENSITIVE, scrub


class Reports:
    def init_reports(self):
        self.schema("""
            CREATE TABLE IF NOT EXISTS reports(
              id TEXT PRIMARY KEY REFERENCES runs(id), data TEXT NOT NULL,
              issued TEXT NOT NULL DEFAULT '');
        """)
        # Recover interrupted runs and upgrade older local databases.
        missing = self.db.execute("SELECT data FROM runs WHERE status NOT IN ('running','queued') "
                                  "AND id NOT IN invalid_runs AND id NOT IN (SELECT id FROM reports)")
        for row in missing:
            self.record_report(json.loads(row[0]))

    def set_report(self, report):
        self.db.execute("INSERT INTO reports(id,data) VALUES(?,?) ON CONFLICT(id) "
                        "DO UPDATE SET data=excluded.data,issued=''",
                        (report["id"], json.dumps(scrub(report), ensure_ascii=False)))

    def _decode_report(self, key, raw):
        try:
            report = json.loads(raw)
            fields = ("agent", "project", "task", "taskId", "status", "disposition", "stat", "tests", "summary")
            if (isinstance(report, dict) and report.get("id") == key
                    and all(isinstance(report.get(k), str) for k in fields)
                    and isinstance(report.get("test"), bool)
                    and isinstance(report.get("files"), list)
                    and all(isinstance(path, str) for path in report["files"])
                    and all(type(report.get(k)) in (int, float) and math.isfinite(report[k])
                            for k in ("duration", "finished"))):
                return scrub(report)
        except (ValueError, TypeError, RecursionError, OverflowError):
            pass
        self.warn("Unreadable reports were skipped. The original records are still in the workspace.")
        return None

    def get_report(self, key):
        row = self.db.execute("SELECT data FROM reports WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("This run has no finished report yet")
        report = self._decode_report(key, row[0])
        if report is None:
            self.db.execute("UPDATE reports SET issued='' WHERE id=?", (key,))
            raise ValueError("This report is unreadable. Review actions are disabled for this run.")
        return report

    def record_report(self, run):
        report = {k: run[k] for k in ("id", "agent", "test", "project", "task", "taskId", "status", "finished")}
        duration = max(0, run["finished"] - (run["started"] or run["finished"]))
        report.update(duration=round(duration, 2), disposition="open", files=[], stat="", tests="", summary="")
        try:
            log = self.log(run)
            summary, tests = digest.evidence(tail(log), tail(log.with_suffix(".answer")))
            if run["error"]:
                summary = run["error"] + ("\n\n" + summary if summary and summary not in run["error"] else "")
            report.update(summary=summary or "No final output recorded.", tests=tests)
            if run["branch"]:
                view = review.snapshot(self.root, run)
                report.update(files=view["files"], stat=view["stat"])
                log.parent.mkdir(exist_ok=True)
                log.with_suffix(".diff").write_bytes(view["diff"].encode("utf-8"))
            elif not run["test"]:
                report["stat"] = ("In-place run. No isolated diff is available." if run.get("inPlace")
                                  else "No worktree was created.")
        except review.DiffUnavailable as exc:
            report.update(files=exc.files, stat=f"{exc.stat}\n{exc}")
        except Exception as exc:
            report["stat"] = f"Could not capture run evidence: {exc}"
        self.set_report(report)

    def inbox(self):
        rows = self.db.execute(
            "SELECT id, data FROM reports WHERE id NOT IN invalid_runs ORDER BY rowid DESC LIMIT 60")
        return [report for key, raw in rows if (report := self._decode_report(key, raw))]

    def history(self, p, reports_only=False):
        if not isinstance(p.get("query", ""), str):
            raise ValueError("Invalid search")
        query = p.get("query", "").strip()
        offset = p.get("offset", 0)
        if type(offset) is not int or offset < 0 or len(query) > 500:
            raise ValueError("Invalid search")
        filter_name = p.get("filter", "Tasks")
        if reports_only and filter_name not in ("Tasks", "Archive", "Tests"):
            raise ValueError("Invalid category")
        rows = self.db.execute("""
            SELECT r.data, p.data, r.id FROM runs r LEFT JOIN reports p ON r.id=p.id AND json_valid(p.data)
             WHERE r.id NOT IN invalid_runs AND
                   (?=0 OR (p.id IS NOT NULL AND (
                       json_extract(p.data,'$.test')=? AND
                       (? OR (json_extract(p.data,'$.disposition')='open')=?))))
               AND (instr(lower(r.data), lower(?)) OR instr(lower(p.data), lower(?)))
             ORDER BY CASE WHEN ? THEN p.rowid ELSE r.rowid END DESC LIMIT 41 OFFSET ?
        """, (reports_only, filter_name == "Tests", filter_name == "Tests", filter_name == "Tasks",
              query, query, reports_only, offset)).fetchall()
        return dict(runs=[scrub(json.loads(row[0])) for row in rows[:40]],
                    reports=[report for _, raw, key in rows[:40]
                             if raw is not None and (report := self._decode_report(key, raw))],
                    more=len(rows) > 40)

    def summary_rows(self, p):
        if (type(p.get("limit", 301)) is not int or type(p.get("today", False)) is not bool
                or any(not isinstance(p.get(k, ""), str) for k in ("project", "agent"))):
            raise ValueError("Invalid report filter")
        clauses = ["id NOT IN invalid_runs", "json_valid(data)", "json_extract(data,'$.test')=0"]
        values = []
        for key in ("agent", "project"):
            if p.get(key):
                clauses.append(f"json_extract(data,'$.{key}')=?")
                values.append(p[key])
        if p.get("today"):
            midnight = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            clauses.append("json_extract(data,'$.finished')>=?")
            values.append(midnight.timestamp())
        rows = self.db.execute("SELECT id, data FROM reports WHERE " + " AND ".join(clauses) +
                               " ORDER BY rowid DESC LIMIT ?", (*values, max(0, min(301, p.get("limit", 301)))))
        return [report for key, raw in rows if (report := self._decode_report(key, raw))]

    def summary(self, p):
        rows = self.summary_rows(p)
        prefix = "Showing the latest 300 matching reports. Narrow the filter for older work.\n" if len(rows) > 300 else ""
        return prefix + digest.digest(rows[:300])

    def siblings(self, run):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT data FROM runs WHERE id NOT IN invalid_runs AND task_id=? AND id!=?", (run["taskId"], run["id"]))]

    def diff(self, key):
        run = self.run(key)
        report = self.get_report(key)
        disabled = dict(token="", canMerge=False, canPush=False, canDiscard=False, canKeep=False)
        file = self.log(run).with_suffix(".diff")
        self.db.execute("UPDATE reports SET issued='' WHERE id=?", (key,))
        if not run["branch"] or report["disposition"] == "discarded":
            return dict(disabled, diff=file.read_bytes().decode("utf-8") if file.exists()
                        else report["stat"] or "No worktree changes for this run.")
        try:
            view = review.snapshot(self.root, run)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            if not file.is_file():
                raise
            archived = file.read_bytes().decode("utf-8")
            return dict(disabled, diff=f"Saved diff (read-only). Live review unavailable: {exc}\n\n{archived}")
        if SENSITIVE.search(view["diff"]):
            return dict(disabled, diff="Sensitive change withheld. Inspect the entire patch in the isolated checkout.")
        if len(view["diff"]) > 240000:
            return dict(disabled, diff=view["diff"][:240000] + "\n\nPreview truncated. Review this change in Git.")
        siblings = self.siblings(run)
        view["canKeep"] = bool(view["canMerge"] and siblings and all(r["finished"] for r in siblings))
        if report["disposition"] == "merged":
            view.update(canMerge=False, canDiscard=False, canKeep=False)
        self.db.execute("UPDATE reports SET issued=? WHERE id=?", (view["token"], key))
        return view

    def action(self, p):
        key, kind, token = p["id"], p["action"], p.get("token")
        report = self.get_report(key)
        run = self.run(key)
        if p.get("confirmed") is not True or not token:
            raise ValueError("View the current diff and confirm this action")
        issued = self.db.execute("SELECT issued FROM reports WHERE id=?", (key,)).fetchone()[0]
        if issued != token:
            raise ValueError("Reopen the diff before confirming")
        choices = {"merge": "merged", "keep": "merged", "discard": "discarded", "push": "pushed"}
        view = self.diff(key)
        if view["token"] != token:
            raise ValueError("The review has changed. Reopen the diff before confirming.")
        if kind not in choices or not view["can" + kind.title()]:
            raise ValueError("This action is no longer available")
        if kind == "discard":
            # Preserve the approved diff, including edits since the run finished.
            path = self.log(run).with_suffix(".diff")
            temp = path.with_suffix(".diff.new")
            temp.write_bytes(view["diff"].encode("utf-8"))
            temp.replace(path)
            report.update(files=view["files"], stat=view["stat"])
        # Validate the other reports before applying a winner to the checkout.
        siblings = [self.get_report(other["id"]) for other in self.siblings(run)] if kind == "keep" else []
        result = review.apply(self.root, run, token, "merge" if kind == "keep" else kind)
        if report["disposition"] != "merged":
            report["disposition"] = choices[kind]
        self.set_report(report)
        for sibling in siblings:
            if sibling["disposition"] in ("open", "pushed"):
                sibling["disposition"] = "archived"
                self.set_report(sibling)
        self._project_cache.pop(run["project"], None)
        self.emit("changed", {})
        return result
