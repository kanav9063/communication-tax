"""One-shot private Site sync. No source credentials, cloud credentials or secrets in files.

Give this process a Site service credential on a protected input stream. The
caller verifies owner-only access before each upload. Only the verified Site
hostname receives it. No redirects or personal GitHub login needed.
"""

import argparse
import getpass
import hashlib
import http.client
import json
import socket
import ssl
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

HOST = "comtax-experiment-atlas.kanav9063.chatgpt.site"


class SyncError(Exception):
    pass


class PrivateMirror:
    def __init__(self, token):
        if not token or any(c.isspace() for c in token):
            raise SyncError("Missing Site authorization")
        self._private = token
        self.context = ssl.create_default_context()

    def request(self, path, packet=None):
        if not path.startswith("/api/") and path != "/catalog.json":
            raise SyncError("Unrecognized operation")
        headers = {
            "OAI-Sites-Authorization": "Bearer " + self._private,
            "Accept": "application/json",
        }
        if packet:
            headers.update({"Content-Type": "application/json", "X-ComTax-Write": "journal-v1"})
        for i in range(5):
            c = http.client.HTTPSConnection(HOST, timeout=32, context=self.context)
            try:
                c.request("PUT" if packet else "GET", path, body=packet, headers=headers)
                r = c.getresponse()
                payload = r.read()
                if r.status not in (429, 500, 502, 503, 504):
                    if r.status not in (200, 201):
                        raise SyncError("HTTP " + str(r.status) + " on " + path.split("?")[0])
                    if r.headers.get_content_type() != "application/json":
                        raise SyncError("Site returned non-JSON")
                    return json.loads(payload)
            except (ConnectionError, http.client.HTTPException, socket.timeout):
                pass
            finally:
                c.close()
            if i < 4:
                time.sleep(2**i)
        raise SyncError("Site did not accept the request after retries")

    def send(self, folder, lane):
        state = self.request("/api/status")
        files = sorted(folder.glob("*.json"), key=lambda p: p.name)
        if not files:
            raise SyncError("No packets selected")
        items = []
        expected = {}
        for path in files:
            if path.is_symlink() or path.stat().st_size >= 1000000:
                raise SyncError("Invalid packet file")
            b = path.read_bytes()
            p = json.loads(b)
            if (
                p.get("lane") != lane
                or p.get("schema") != "comtax.site/1"
                or p.get("plan") != state["plan"]
                or path.name != p["cell"] + "." + hashlib.sha256(b).hexdigest() + ".json"
            ):
                raise SyncError("Packet does not match the requested lane, digest or plan")
            cell = p["cell"]
            if lane == "archive":
                if cell in expected:
                    raise SyncError("Duplicate archive packet")
                expected[cell] = p["rows"]
            else:
                planned = expected.setdefault(cell, {})
                for row in p["rows"]:
                    k = (row["run"], row["attempt"])
                    if k in planned:
                        raise SyncError(
                            "Duplicate attempt in one export. Publish a fresh snapshot."
                        )
                    deliveries = [v["words"] for v in row["events"] if v["kind"] == "delivery"]
                    planned[k] = {
                        **{key: row[key] for key in ("head", "ended", "status", "outcome")},
                        "words": sum(deliveries),
                        "messages": len(deliveries),
                        "flags": len(row["flags"]),
                        "scoreIds": sorted(s["id"] for s in row["scores"]),
                    }
            items.append(
                (
                    min((row["ended"] for row in p["rows"]), default="")
                    if lane != "archive"
                    else "",
                    p["cell"],
                    path,
                    hashlib.sha256(b).hexdigest(),
                )
            )
        saved = 0
        last = {}
        for _, cell, path, receipt in sorted(items):
            b = path.read_bytes()
            if hashlib.sha256(b).hexdigest() != receipt:
                raise SyncError("Packet changed during upload")
            if cell in last and time.monotonic() - last[cell] < 1.1:
                time.sleep(max(0, 1.1 + last[cell] - time.monotonic()))
            resp = self.request("/api/evidence", b)
            last[cell] = time.monotonic()
            if resp.get("id") != lane + "/" + cell or resp.get("status") not in (
                "saved",
                "unchanged",
            ):
                raise SyncError("Incorrect receipt")
            saved += resp.get("updates", 0)
        final = self.request("/api/status")
        if final["plan"] != state["plan"]:
            raise SyncError("Catalog revision changed")
        verified = 0
        for cell in last:
            if lane + "/" + cell not in final["all"]:
                raise SyncError("Missing published cell")
            view = self.request("/api/cell?" + urlencode(dict(lane=lane, cell=cell)))
            rows = view.get("rows", [])
            if lane == "archive":
                if rows != expected[cell]:
                    raise SyncError("Archive readback differs")
            else:
                actual = {(r["run"], r["attempt"]): r for r in rows}
                if len(actual) != len(rows):
                    raise SyncError("Duplicate remote attempt")
                for key, fields in expected[cell].items():
                    found = actual.get(key)
                    if found is None or any(found.get(k) != v for k, v in fields.items()):
                        raise SyncError("Published attempt or score IDs differ from the export")
            verified += len(expected[cell])
        return {
            "cells": len(last),
            "packets": len(items),
            "updates": saved,
            "verified": verified,
            "lane": lane,
        }

    def dialogues(self, folder, one=False):
        """Allow only the exact independently reviewed projections named by the private Site."""
        from concurrent.futures import ThreadPoolExecutor

        catalog = self.request("/catalog.json")
        pins = catalog["checks"]["reader"]
        if len(pins["packets"]) != 320:
            raise SyncError("Wrong reader pin set")
        jobs = list(sorted(pins["packets"].items()))
        if one:
            jobs = [("s03.00", dict(jobs)["s03.00"])]

        def send(job):
            key, h = job
            path = folder / (key + "." + h + ".json")
            if path.is_symlink() or path.stat().st_size >= 1000000:
                raise SyncError("Invalid reader packet")
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() != h:
                raise SyncError("Dialogue export changed")
            part = json.loads(body)
            if part["plan"] != catalog["plan"] or key != part["arm"] + "." + part["part"]:
                raise SyncError("Wrong transcript cohort")
            r = self.request("/api/dialogue", body)
            if (
                r.get("stored") != key
                or r.get("digest") != h
                or r.get("episodes") != len(part["rows"])
            ):
                raise SyncError("Wrong packet receipt")
            for task, trial, head, events in (part["rows"][0], part["rows"][-1]):
                record = self.request(
                    "/api/dialogue?" + urlencode(dict(arm=part["arm"], task=task, trial=trial))
                )
                if (
                    not record.get("available")
                    or record.get("head") != head
                    or record.get("events") != events
                    or record.get("packet") != h
                ):
                    raise SyncError("Transcript does not match receipt")
            return r["episodes"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            saved = sum(pool.map(send, jobs))
        return dict(packets=len(jobs), verified_edges=2 * len(jobs), episodes=saved)

    def verify_archive(self):
        catalog = self.request("/catalog.json")
        arms = catalog["checks"]["legacy"]["arms"]
        status = self.request("/api/status")
        if status["plan"] != catalog["plan"]:
            raise SyncError("Site revisions differ")
        total = 0
        for arm, summary in arms.items():
            page = self.request("/api/cell?" + urlencode(dict(lane="archive", cell=arm)))
            rows = page["rows"]
            actual = hashlib.sha256(
                json.dumps(rows, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
            ).hexdigest()
            if (
                actual != summary["digest"]
                or len(rows) != summary["n"]
                or status["all"]["archive/" + arm]["successful"] != sum(x[2] for x in rows)
            ):
                raise SyncError("Archived rows differ from release")
            total += len(rows)
        return {"verified": total, "arms": len(arms), "plan": status["plan"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action", choices=["status", "upload", "verify-archive", "reader-example", "reader"]
    )
    p.add_argument("--lane", choices=["archive", "study", "pilot"])
    p.add_argument("--folder", type=Path)
    opts = p.parse_args()
    if opts.action in ("reader", "reader-example") and not opts.folder:
        p.error("Provide the masked transcript folder")
    if opts.action == "upload" and not (opts.folder and opts.lane):
        p.error("Select an explicit lane and packet folder")
    try:
        key = (
            getpass.getpass("Private Site service credential (hidden) ")
            if sys.stdin.isatty()
            else sys.stdin.readline().strip()
        )
        site = PrivateMirror(key)
        if opts.action == "upload":
            result = site.send(opts.folder, opts.lane)
        elif opts.action == "verify-archive":
            result = site.verify_archive()
        elif opts.action in ("reader", "reader-example"):
            result = site.dialogues(opts.folder, opts.action == "reader-example")
        else:
            s = site.request("/api/status")
            result = {"plan": s.get("plan"), "cells": len(s["all"])}
        print(json.dumps(result))
    except (Exception, KeyboardInterrupt) as exc:
        print(
            str(exc)
            if isinstance(exc, SyncError)
            else "Private sync failed (" + type(exc).__name__ + ")",
            file=sys.stderr,
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
