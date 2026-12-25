"""No checkout content changes in the Pro compatibility layer."""

import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from prepare_image import checksum, sleep_link


class AliasTests(TestCase):
    def test_only_exposes_the_existing_executable(self):
        hashes = set()
        for _ in range(2):
            with TemporaryDirectory() as temp:
                layer = sleep_link(Path(temp), {b"bin/sleep", b"usr/bin/timeout"})
                hashes.add(checksum(layer))
                with tarfile.open(layer) as src:
                    [item] = src.getmembers()
                    self.assertTrue(item.issym())
                    self.assertEqual(
                        (item.name, item.linkname, item.size), ("usr/bin/sleep", "/bin/sleep", 0)
                    )
        self.assertEqual(len(hashes), 1)

    def test_no_replacement_and_no_invented_dependency(self):
        for files in [
            {b"usr/bin/sleep", b"usr/bin/timeout", b"bin/sleep"},
            {b"bin/sleep"},
            {b"usr/bin/timeout"},
            {b"bin/sleep", b"usr/bin/timeout", b"bin/.wh.sleep"},
        ]:
            with TemporaryDirectory() as temp, self.assertRaises(ValueError):
                sleep_link(Path(temp), files)
