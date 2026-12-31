from __future__ import annotations

MODES = ("simulated", "strict", "real")
EQUAL, PARTIAL, DIVERGES = "equal", "PARTIAL", "DIVERGES"
REFUSED = (DIVERGES, DIVERGES, DIVERGES)
VERDICTS = {
    "loop that ends": (PARTIAL, PARTIAL, EQUAL),
    "table of masks": (DIVERGES, EQUAL, DIVERGES),
    "table of masks of a quotient": (EQUAL, EQUAL, EQUAL),
    "table stack": (DIVERGES, EQUAL, DIVERGES),
    "table stack constant": (DIVERGES, EQUAL, DIVERGES),
    "table stack helper": (DIVERGES, EQUAL, DIVERGES),
    "undefined after a branch": (EQUAL, EQUAL, EQUAL),
    "undefined at an index": (EQUAL, EQUAL, EQUAL),
    "wide mask of a quotient": (DIVERGES, EQUAL, EQUAL),
}
EACH_BIT = "each entry is seen, not each bit of each entry"
EACH_ENTRY = "or for `stack-index` that each entry is right"
NOTHING_AFTER = "Nothing after that is compared, and the case never counts among those that a verdict needs."
LIMITS = {
    "loop that ends": ("the million turns of the C outlast the replay", "With real callees, nothing is named: the two other modes are needed."),
    "table of masks": ("the false bit of the third mask is never the one shifted", EACH_BIT),
    "table of masks of a quotient": ("the rank that shows the false bit comes from a division", EACH_BIT),
    "table stack": ("the false entry is not drawn, and the line excuses it", EACH_ENTRY),
    "table stack constant": ("the false entry is not drawn, and the line excuses it", EACH_ENTRY),
    "table stack helper": ("the false entry is not drawn, and the line excuses it", EACH_ENTRY),
    "undefined after a branch": ("the false value is written after the undefined read", NOTHING_AFTER),
    "undefined at an index": ("the false value is written after the undefined read", NOTHING_AFTER),
    "wide mask of a quotient": ("no drawn quotient holds the thirteenth bit alone", "one bit too wide or too narrow, on an argument or an answer, or after a division"),
}
SEEN_IN_NO_MODE = ("table of masks of a quotient", "undefined after a branch", "undefined at an index")
