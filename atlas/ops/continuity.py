"""Optional, preauthorized handling of a verified no-action response.

There is no resampling. A valid answer, including a wrong one, never visits the
incident classifier. Failures without an exact classification still stop the
batch. This policy changes admission of untouched IDs only.
"""

from collections import deque

from comtax.ledger import digest
from comtax.plan import require
from comtax.site import private_write
from ops.incidents import incident

POLICY = {
    "name": "retain-verified-no-action/1",
    "window": 20,
    "pause_at": 3,
    "consecutive": 2,
}


class Continuity:
    def __init__(self, root, policy=None):
        require(
            policy is None or digest(policy) == digest(POLICY),
            "Unrecognized incident policy",
        )
        self.root = root
        self.enabled = policy is not None
        self.recent = deque(maxlen=POLICY["window"])
        self.stopped = None

    def record(self, report):
        """Inspect every incident, including ones that arrive during drain."""
        if report["ready"]:
            self.recent.append(False)
        elif self.enabled and report.get("status") == "failure":
            try:
                run = report["run"]
                proof = incident(self.root / "runs" / run)
                require(proof["run"] == run and proof["outcome"] is None, "Wrong incident")
                private_write(self.root / "incidents" / (run + ".json"), proof)
                report["incident"] = digest(proof)
                self.recent.append(True)
                streak = POLICY["consecutive"]
                if sum(self.recent) >= POLICY["pause_at"] or (
                    len(self.recent) >= streak and all(list(self.recent)[-streak:])
                ):
                    self.stopped = self.stopped or "repeated-no-action"
            except Exception as exc:
                report["incident_error"] = type(exc).__name__
                self.stopped = self.stopped or "unverified-incident"
        else:
            self.stopped = self.stopped or "review-required"
        return self.stopped is None
