"""A worker-local, append-only evidence journal. Python 3.11, no dependencies."""

import contextlib
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import zlib
from pathlib import Path

SCHEMA = "comtax.journal/1"


def DAY():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")


def wire(o):
    return json.dumps(
        o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(o):
    return hashlib.sha256(wire(o)).hexdigest()


DENY = re.compile(
    r"^(?:authorization|proxy.authorization|x.api.key|api.key|access.token|refresh.token|cookie|set.cookie|password|secret|client.secret|private.key|headers|credentials|signature|thoughtSignature|redacted_thinking)$",
    re.I,
)
SENSITIVE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9_.~-]{12,}|-----BEGIN [\w ]*PRIVATE KEY-----|(?:sk-|ghp_|github_pat_|AIza|ya29\.)[\w.-]{18,})",
    re.I,
)


def check_clean(obj):
    """Reject credentials before persistence. Callers send model bodies, never headers."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str) or DENY.fullmatch(k):
                raise ValueError("Disallowed transport field")
            check_clean(v)
    elif isinstance(obj, (tuple, list)):
        for v in obj:
            check_clean(v)
    elif isinstance(obj, str) and SENSITIVE.search(obj):
        raise ValueError("Potential credential, payload quarantined before logging")


DDL = """
CREATE TABLE IF NOT EXISTS attempts(
 aid TEXT PRIMARY KEY, lane TEXT NOT NULL, run TEXT NOT NULL, attempt INTEGER NOT NULL,
 UNIQUE(lane,run,attempt));
CREATE TABLE IF NOT EXISTS events(
 aid TEXT NOT NULL REFERENCES attempts(aid), seq INTEGER NOT NULL, kind TEXT NOT NULL,
 prev TEXT NOT NULL, hash TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY(aid,seq));
CREATE TABLE IF NOT EXISTS scores(
 id TEXT PRIMARY KEY, aid TEXT NOT NULL REFERENCES attempts(aid),
 metric TEXT NOT NULL, version TEXT NOT NULL, reviewer TEXT NOT NULL, data BLOB NOT NULL,
 UNIQUE(aid,metric,version,reviewer));
CREATE TABLE IF NOT EXISTS artifacts(
 hash TEXT PRIMARY KEY, typ TEXT NOT NULL, size INTEGER NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""
TERMINAL = {"finish", "failure", "aborted"}


class Ledger:
    def __init__(self, file, *, read_only=False):
        p = Path(file).absolute()
        if p.is_symlink():
            raise PermissionError("Journal must be a plain file")
        if p.exists() and p.stat().st_mode & 0o077:
            raise PermissionError("Require private journal")
        if not read_only:
            p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not p.exists():
                try:
                    os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                except FileExistsError:
                    pass
            if p.stat().st_mode & 0o077:
                raise PermissionError("Require a private journal (0600)")
        self.db = sqlite3.connect(
            p.as_uri() + ("?mode=ro" if read_only else "?mode=rw"),
            uri=True,
            isolation_level=None,
            timeout=30,
        )
        self.db.execute("PRAGMA foreign_keys=ON")
        if not read_only:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.executescript(DDL)
            self.db.execute("INSERT OR IGNORE INTO settings VALUES ('schema',?)", (SCHEMA,))
            for tab in ["attempts", "events", "scores", "artifacts", "settings"]:
                for op in ["UPDATE", "DELETE"]:
                    self.db.execute(f"""CREATE TRIGGER IF NOT EXISTS lock_{tab}_{op}
                    BEFORE {op} ON {tab} BEGIN SELECT RAISE(ABORT,'append only'); END""")
        if self.db.execute("SELECT v FROM settings WHERE k='schema'").fetchone() != (SCHEMA,):
            raise ValueError("Incompatible schema")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    @contextlib.contextmanager
    def write(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def start(self, lane, run, meta, attempt=1):
        if (
            lane not in {"fixture", "pilot", "study", "archive"}
            or type(attempt) is not int
            or attempt < 1
        ):
            raise ValueError("Bad lane or attempt")
        if not re.fullmatch(r"[a-z0-9_.:-]{1,160}", run):
            raise ValueError("Bad run id")
        if not isinstance(meta, dict):
            raise ValueError("Attempt metadata required")
        aid = f"{lane}:{run}:{attempt}"
        with self.write():
            if attempt > 1:
                prev = self.db.execute(
                    "SELECT kind,data FROM events WHERE aid=? ORDER BY seq DESC LIMIT 1",
                    (f"{lane}:{run}:{attempt - 1}",),
                ).fetchone()
                if (
                    not prev
                    or prev[0] not in ("failure", "aborted")
                    or not meta.get("retry_reason")
                ):
                    raise ValueError("Retry requires a recorded incident and an explanation")
                prior = json.loads(zlib.decompress(prev[1]))["payload"]
                if not prior.get("retryable") and not meta.get("retry_review"):
                    raise ValueError("Non-transient failure needs a review note")
                if attempt > 3 and not meta.get("retry_review"):
                    raise ValueError("Repeated failures need a review note")
            self.db.execute("INSERT INTO attempts VALUES (?,?,?,?)", (aid, lane, run, attempt))
            self._event(aid, "start", dict(meta=meta, lane=lane, run=run, attempt=attempt))
        return aid

    def _event(self, aid, kind, data):
        if not re.fullmatch(r"[a-z_]{1,48}", kind):
            raise ValueError("Invalid event kind")
        check_clean(data)
        tail = self.db.execute(
            "SELECT seq,hash,kind FROM events WHERE aid=? ORDER BY seq DESC LIMIT 1", (aid,)
        ).fetchone()
        if (tail and (tail[2] in TERMINAL or kind == "start")) or (not tail and kind != "start"):
            raise ValueError("Invalid event order or attempt closed")
        seq, prev = (tail[0] + 1, tail[1]) if tail else (0, "0" * 64)
        row = dict(aid=aid, seq=seq, time=DAY(), kind=kind, prev=prev, payload=data)
        h = digest(row)
        self.db.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?)",
            (aid, seq, kind, prev, h, zlib.compress(wire(row), 3)),
        )
        return h

    def event(self, aid, kind, **data):
        with self.write():
            return self._event(aid, kind, data)

    def attempts(self):
        return list(self.db.execute("SELECT aid,lane,run,attempt FROM attempts ORDER BY rowid"))

    def since(self, aid, offset, previous):
        """Check a newly committed suffix against an independently retained prefix head."""
        if (
            type(offset) is not int
            or offset < 0
            or not re.fullmatch("[0-9a-f]{64}", previous)
            or (offset == 0) != (previous == "0" * 64)
        ):
            raise ValueError("Invalid resume point")
        rows = []
        prev = previous
        for seq, kind, parent, h, data in self.db.execute(
            "SELECT seq,kind,prev,hash,data FROM events WHERE aid=? AND seq>=? ORDER BY seq",
            (aid, offset),
        ):
            r = json.loads(zlib.decompress(data))
            if (
                seq != offset + len(rows)
                or seq != r["seq"]
                or parent != prev
                or r["prev"] != prev
                or r["aid"] != aid
                or r["kind"] != kind
                or digest(r) != h
            ):
                raise ValueError("Trace integrity failed")
            prev = h
            rows.append(dict(**r, hash=h))
        return rows

    def trace(self, aid):
        rows = self.since(aid, 0, "0" * 64)
        if not rows:
            raise KeyError(aid)
        p = rows[0]["payload"]
        if (
            rows[0]["kind"] != "start"
            or (p["lane"], p["run"], p["attempt"])
            != self.db.execute(
                "SELECT lane,run,attempt FROM attempts WHERE aid=?", (aid,)
            ).fetchone()
        ):
            raise ValueError("Attempt index differs from journal")
        return rows

    def artifact(self, aid, label, content, typ="text/plain"):
        """Exact UTF-8 artifacts, e.g. patches, grader reports, stdout and stderr."""
        if not isinstance(content, str):
            raise TypeError("Only reviewed text artifacts")
        check_clean(content)
        b = content.encode()
        h = hashlib.sha256(b).hexdigest()
        with self.write():
            self.db.execute(
                "INSERT OR IGNORE INTO artifacts VALUES(?,?,?,?)",
                (h, typ, len(b), zlib.compress(b, 3)),
            )
            self._event(aid, "artifact", dict(label=label, sha256=h, bytes=len(b), media=typ))
        return h

    def fetch(self, h):
        size, raw = self.db.execute("SELECT size,data FROM artifacts WHERE hash=?", (h,)).fetchone()
        b = zlib.decompress(raw)
        if len(b) != size or hashlib.sha256(b).hexdigest() != h:
            raise ValueError("Corrupt artifact")
        return b.decode()

    def add_score(
        self, aid, metric, version, value, *, reviewer, rubric, notes="", evidence=(), details=None
    ):
        """Corrections require a new version. Never replace the earlier judgment."""
        rows = self.trace(aid)
        if rows[-1]["kind"] not in TERMINAL:
            raise ValueError("Unfinished attempt")
        if not all(isinstance(a, str) and a.strip() for a in (metric, version, reviewer, rubric)):
            raise ValueError("Metric, version, reviewer and rubric required")
        evidence = list(evidence)
        if any(type(i) is not int or not 0 <= i < len(rows) for i in evidence):
            raise ValueError("Missing event")
        if not isinstance(notes, str) or (details is not None and not isinstance(details, dict)):
            raise ValueError("Invalid notes or score details")
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError("Expected a finite score or null")
        item = dict(
            aid=aid,
            head=rows[-1]["hash"],
            time=DAY(),
            metric=metric,
            version=version,
            reviewer=reviewer,
            rubric=rubric,
            rubric_hash=digest(rubric),
            value=value,
            notes=notes,
            evidence=list(evidence),
            details=details or {},
        )
        check_clean(item)
        h = digest(item)
        with self.write():
            self.db.execute(
                "INSERT INTO scores VALUES (?,?,?,?,?,?)",
                (h, aid, metric, version, reviewer, zlib.compress(wire(item))),
            )
        return h

    def scores(self, aid):
        out = []
        for h, metric, version, reviewer, raw in self.db.execute(
            "SELECT id,metric,version,reviewer,data FROM scores WHERE aid=? ORDER BY rowid", (aid,)
        ):
            r = json.loads(zlib.decompress(raw))
            if (
                digest(r) != h
                or r["aid"] != aid
                or r["rubric_hash"] != digest(r["rubric"])
                or (metric, version, reviewer) != (r["metric"], r["version"], r["reviewer"])
            ):
                raise ValueError("Bad score receipt")
            out.append(dict(**r, id=h))
        return out

    def quick_check(self):
        if self.db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Database integrity error")
        if self.db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Orphan rows")
        expected = {
            f"lock_{t}_{cmd}"
            for t in ("attempts", "events", "scores", "artifacts", "settings")
            for cmd in ("UPDATE", "DELETE")
        }
        observed = {
            a for (a,) in self.db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
        }
        if not expected <= observed:
            raise ValueError("Missing append-only protection")
        if self.db.execute(
            "SELECT aid FROM attempts EXCEPT SELECT aid FROM events LIMIT 1"
        ).fetchone():
            raise ValueError("Missing event history")
        return True

    def interrupted(self):
        """Report unfinished attempts. Never assume a slow worker died."""
        return list(
            self.db.execute("""
          SELECT a.aid, e.seq, e.hash, e.kind FROM attempts a JOIN events e ON a.aid=e.aid
          WHERE e.seq=(SELECT MAX(x.seq) FROM events x WHERE x.aid=a.aid)
            AND e.kind NOT IN ('finish','failure','aborted') ORDER BY a.aid""")
        )

    def retire(self, aid, head, reason, reviewer):
        """Guard against a late worker finishing while an incident is inspected."""
        if not (reason and reviewer):
            raise ValueError("Incident and reviewer required")
        with self.write():
            current = self.db.execute(
                "SELECT hash,kind FROM events WHERE aid=? ORDER BY seq DESC LIMIT 1", (aid,)
            ).fetchone()
            if not current or current[0] != head or current[1] in TERMINAL:
                raise ValueError("Changed or closed")
            return self._event(
                aid,
                "aborted",
                dict(reason=reason, reviewer=reviewer, last_head=head, retryable=True),
            )

    def backup(self, path):
        p = Path(path)
        os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with contextlib.closing(sqlite3.connect(p)) as dst:
            self.db.backup(dst)
