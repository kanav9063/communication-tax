from unittest import TestCase
from unittest.mock import Mock, patch

from align_verified import SPHINX_PATCHES, check_build_change
from comtax.plan import TASKS


class BuildChangeTests(TestCase):
    def test_registered_only(self):
        self.assertEqual(
            {k for k in TASKS["verified"] if k.startswith("sphinx-doc__")}, set(SPHINX_PATCHES)
        )
        task = next(iter(SPHINX_PATCHES))
        for files in ["M\ttox.ini\nM\tother", "M\ttox.ini", "M\tsetup.py\nM\ttox.ini"]:
            box = Mock()
            box.git.side_effect = [files, "changed patch"]
            with self.assertRaises(ValueError):
                check_build_change(box, task, "base", "before")

    def test_sphinx_build_only(self):
        import hashlib

        box = Mock()
        box.git.side_effect = ["M\ttox.ini\n", "reviewed patch"]
        with patch.dict(SPHINX_PATCHES, {"fixture": hashlib.sha256(b"reviewed patch").hexdigest()}):
            self.assertEqual(
                check_build_change(box, "fixture", "target", "source"), "sphinx-setup-alignment-v1"
            )
        self.assertIn("--full-index", box.git.call_args.args)

    def test_only_restores_report_verbosity(self):
        from align_verified import report_options

        box = Mock()
        self.assertEqual(report_options(box, dict(version="setuptools-alignment-v1")), [])
        box.checked.assert_not_called()
        proof = dict(version="sphinx-setup-alignment-v1")
        box.checked.return_value = "-q"
        with self.assertRaises(ValueError):
            report_options(box, proof)
        self.assertNotIn("reporting", proof)
        box.checked.return_value = ""
        self.assertEqual(report_options(box, proof), ["--change", "ENV PYTEST_ADDOPTS=-rA"])
        self.assertEqual(proof["reporting"], {"PYTEST_ADDOPTS": "-rA"})

    def test_reviewed_permission_change_no_blob_edit(self):
        import hashlib

        from align_verified import verify_permissions

        a = "a" * 40
        raw = f":100644 100755 {a} {a} M\tREADME.rst\n"

        def check(v):
            return 1, hashlib.sha256(v.encode()).hexdigest()

        verify_permissions(raw, check(raw))
        for bad in (
            raw.replace(a, "b" * 40, 1),
            raw.replace("100755", "100644"),
            raw.replace(" M", " A"),
            raw + raw,
        ):
            with self.assertRaises(ValueError):
                verify_permissions(bad, check(bad))
        with self.assertRaises(ValueError):
            verify_permissions(raw.replace("README", "OTHER"), check(raw))

    def test_single_pin(self):
        box = Mock()
        box.git.side_effect = [
            "M\tpyproject.toml\n",
            'requires = ["setuptools", "wheel"]',
            'requires = ["setuptools==68.0.0", "wheel"]',
        ]
        self.assertEqual(
            check_build_change(box, "other", "base", "setup"), "setuptools-alignment-v1"
        )
