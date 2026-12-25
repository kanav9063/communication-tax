"""A reference alphabet gives identical scores on the different worker Python versions."""

from bisect import bisect_right

from .ledger import digest
from .plan import read, require

REF = read("letters.json")
LOOKUP = "d442f702669dcc9ec9b2762ba8957ad2317ab5059f0fc804f4d26fb4a71f52e5"
require(
    digest(REF) == "a14a2c7e6d4cc795c36d318198571e253482d7c51ada38f5f34412fc3a2ed48d",
    "Letter table content changed",
)
require(
    REF["unicode"] == "15.0.0" and REF["lookup_sha256"] == LOOKUP, "Unknown letter classification"
)
STARTS, CLASSES = zip(*REF["ranges"])
require(STARTS[0] == 0 and tuple(sorted(set(STARTS))) == STARTS, "Invalid letter boundaries")


def label(ch):
    return REF["labels"][CLASSES[bisect_right(STARTS, ord(ch)) - 1]]
