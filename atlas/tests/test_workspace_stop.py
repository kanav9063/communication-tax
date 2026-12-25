from copy import deepcopy
from unittest import TestCase

from comtax.plan import MODELS
from ops.workspace_stop import UNFINISHED_COMMAND, verify_workspace_stop

ROW = dict(setting="verified", method="solver", model="haiku")


def recorded():
    header = dict(call="A", role="solver", model=MODELS["haiku"]["endpoint"])
    args = {"command": "python -m pytest"}
    tools = [dict(id="C", name="run_shell", arguments=deepcopy(args))]
    return [
        dict(kind="start", payload={}),
        dict(kind="request", payload=header),
        dict(kind="response", payload=dict(**header, tools=deepcopy(tools))),
        dict(kind="batch", payload=dict(actor="solver", tools=tools)),
        dict(
            kind="tool_call",
            payload=dict(
                actor="solver",
                tool_id="C",
                name="run_shell",
                arguments=args,
                dispatched=deepcopy(args),
            ),
            time="2026-12-25T10:00:00+00:00",
        ),
        dict(
            kind="failure",
            payload=dict(
                code="Incomplete",
                message="Workspace command did not finish",
                phase="environment",
                retryable=False,
                tool_id="C",
            ),
            time="2026-12-25T10:01:30+00:00",
        ),
    ]


class WorkspaceTests(TestCase):
    def test_ungraded_dispatch(self):
        self.assertEqual(verify_workspace_stop(recorded(), ROW), UNFINISHED_COMMAND)
        tx = recorded()
        tx[2]["payload"]["tools"].insert(
            0, dict(id="B", name="run_shell", arguments={"command": "ls"})
        )
        tx[3]["payload"]["tools"] = deepcopy(tx[2]["payload"]["tools"])
        tx[4:4] = [dict(kind=k, payload=dict(tool_id="B")) for k in ["tool_call", "tool_result"]]
        self.assertEqual(verify_workspace_stop(tx, ROW), UNFINISHED_COMMAND)
        tx[5]["payload"]["tool_id"] = "C"
        with self.assertRaises(ValueError):
            verify_workspace_stop(tx, ROW)

    def test_intervening_checkout_change_must_match_a_completed_command(self):
        events = recorded()
        args = {"command": "ls"}
        tool = dict(id="B", name="run_shell", arguments=args)
        for i in [2, 3]:
            events[i]["payload"]["tools"].insert(0, deepcopy(tool))
        files = dict(
            available=True, tracked="a" * 64, tracked_dirty=False, new_paths="b" * 64, untracked=0
        )
        events[4:4] = [
            dict(
                kind="tool_call",
                payload=dict(
                    actor="solver",
                    name="run_shell",
                    tool_id="B",
                    arguments=args,
                    dispatched=deepcopy(args),
                ),
            ),
            dict(
                kind="diagnostic",
                payload=dict(source="checkout_change", step=1, before=files, after=deepcopy(files)),
            ),
            dict(
                kind="tool_result",
                payload=dict(actor="solver", tool_id="B", name="run_shell", result="ok"),
            ),
        ]
        self.assertEqual(verify_workspace_stop(events, ROW), UNFINISHED_COMMAND)
        for index, change in [
            (4, dict(tool_id="C")),
            (4, dict(name="finish_work")),
            (4, dict(dispatched={"command": "different"})),
            (4, dict(actor="user")),
            (5, dict(source="checkout_final")),
            (5, dict(before={})),
            (5, dict(step=-1)),
            (6, dict(tool_id="C")),
            (6, dict(actor="user")),
        ]:
            tx = deepcopy(events)
            tx[index]["payload"].update(change)
            with self.assertRaises(ValueError):
                verify_workspace_stop(tx, ROW)
        for i in (4, 6):
            tx = deepcopy(events)
            tx.pop(i)
            with self.assertRaises(ValueError):
                verify_workspace_stop(tx, ROW)
        tx = deepcopy(events)
        tx.insert(6, deepcopy(tx[5]))
        with self.assertRaises(ValueError):
            verify_workspace_stop(tx, ROW)

    def test_other_failure_is_never_classified(self):
        for i, k, v in [
            (1, "role", "user"),
            (2, "model", "different"),
            (3, "tools", []),
            (-2, "actor", "user"),
            (-2, "dispatched", dict(command="pwd")),
            (-1, "tool_id", "D"),
            (-1, "phase", "solver"),
            (-1, "retryable", True),
            (-1, "message", "Checkout runner timed out"),
        ]:
            tx = recorded()
            tx[i]["payload"][k] = v
            with self.subTest(field=k), self.assertRaises(ValueError):
                verify_workspace_stop(tx, ROW)
        for row in [dict(ROW, method="conditional"), dict(ROW, setting="sql")]:
            with self.assertRaises(ValueError):
                verify_workspace_stop(recorded(), row)
        tx = recorded()
        tx[-1]["time"] = "2026-12-25T10:00:01+00:00"
        with self.assertRaises(ValueError):
            verify_workspace_stop(tx, ROW)

    def test_early_exit_requires_independent_operator_review(self):
        from ops.workspace_stop import EARLY_DISPATCH_END

        tx = recorded()
        tx[-1]["time"] = "2026-12-25T10:01:25+00:00"
        self.assertEqual(verify_workspace_stop(tx, ROW, early=True), EARLY_DISPATCH_END)
        with self.assertRaises(ValueError):
            verify_workspace_stop(recorded(), ROW, early=True)
        with self.assertRaises(ValueError):
            verify_workspace_stop(tx, ROW)
        tx[-2]["payload"]["dispatched"]["command"] = "different"
        with self.assertRaises(ValueError):
            verify_workspace_stop(tx, ROW, early=True)


class SealTests(TestCase):
    @staticmethod
    def submission():
        tx = recorded()
        for i in (2, 3):
            tx[i]["payload"]["tools"] = [dict(id="C", name="finish_work", arguments={})]
        tx[-2]["payload"].update(name="finish_work", arguments={}, dispatched={})
        tx.insert(
            -1,
            dict(
                kind="diagnostic", payload=dict(source="checkout_final", files=dict(available=True))
            ),
        )
        return tx

    def test_quarantined_payload_stays_ungraded(self):
        from ops.workspace_stop import SEAL_QUARANTINE, verify_seal_stop

        tx = self.submission()
        tx[-1]["payload"].update(
            code="ValueError",
            message="Potential credential, payload quarantined before logging",
        )
        self.assertEqual(verify_seal_stop(tx, ROW), SEAL_QUARANTINE)
        for kind in ("artifact", "grade", "finish"):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                verify_seal_stop([{"kind": kind, "payload": {}}] + tx, ROW)
        for k, v in (("retryable", True), ("code", "Incomplete"), ("phase", "solver")):
            with self.subTest(field=k), self.assertRaises(ValueError):
                bad = deepcopy(tx)
                bad[-1]["payload"][k] = v
                verify_seal_stop(bad, ROW)
        tx[-2]["payload"]["files"]["available"] = False
        with self.assertRaises(ValueError):
            verify_seal_stop(tx, ROW)

    def test_interrupted_seal_is_separate_from_command(self):
        from ops.workspace_stop import SEAL_INTERRUPTED, SEAL_LIMIT, verify_seal_stop

        tx = self.submission()
        self.assertEqual(verify_seal_stop(tx, ROW), SEAL_INTERRUPTED)
        overflow = deepcopy(tx)
        overflow[-1]["payload"]["message"] = "Command output exceeded recording limit"
        self.assertEqual(verify_seal_stop(overflow, ROW), SEAL_LIMIT)
        overflow[-1]["payload"]["phase"] = "solver"
        with self.assertRaises(ValueError):
            verify_seal_stop(overflow, ROW)
        nonzero = deepcopy(tx)
        nonzero[-1]["payload"]["message"] = "Checkout setup or sealing command failed"
        self.assertEqual(verify_seal_stop(nonzero, ROW), "offline-patch-seal-nonzero/1")
        nonzero[-2]["payload"]["source"] = "checkout_change"
        with self.assertRaises(ValueError):
            verify_seal_stop(nonzero, ROW)
        unknown = deepcopy(tx)
        unknown[-1]["payload"]["message"] = "Command output exceeded recording limit?"
        with self.assertRaises(ValueError):
            verify_seal_stop(unknown, ROW)
        with self.assertRaises(ValueError):
            verify_workspace_stop(tx, ROW)
        for i, k, v in [
            (-2, "source", "checkout_change"),
            (-1, "tool_id", "D"),
            (-1, "retryable", True),
            (-3, "arguments", dict(command="pwd")),
            (1, "role", "simulator"),
        ]:
            bad = deepcopy(tx)
            bad[i]["payload"][k] = v
            with self.assertRaises(ValueError):
                verify_seal_stop(bad, ROW)
        with self.assertRaises(ValueError):
            verify_seal_stop(tx + [dict(kind="finish")], ROW)
