from __future__ import annotations

MODES = ("simulated", "strict", "real")
EQUAL, PARTIAL, DIVERGES = "equal", "PARTIAL", "DIVERGES"
REFUSED = (DIVERGES, DIVERGES, DIVERGES)
UNKNOWN_CUTS = tuple(f"unknown cut {each}" for each in (
    "of a structure without a tag",
    "of a structure with an attribute",
    "of a field with an attribute",
    "of a field after a pointer",
    "written between parentheses",
    "written by a macro",
    "written through an array",
    "by a variable of the type of a field",
    "by a type that is a pointer",
    "by the pointer of a helper",
    "by the view of a structure",
    "written between parentheses after a condition",
    "in a macro",
    "by a constant type",
))
VERDICTS = {
    "value stored behind guards": (EQUAL, EQUAL, EQUAL),
    "loop that ends": (PARTIAL, PARTIAL, EQUAL),
    "table of masks of a quotient": (EQUAL, EQUAL, EQUAL),
    "undefined after a branch": (EQUAL, EQUAL, EQUAL),
    "undefined at an index": (EQUAL, EQUAL, EQUAL),
    "wide mask of a quotient": (DIVERGES, DIVERGES, EQUAL),
    "held cut of a nested field": (EQUAL, EQUAL, EQUAL),
    "held cut of a returned value": (EQUAL, EQUAL, EQUAL),
    "held cut by a mask": (EQUAL, EQUAL, EQUAL),
    "held cut twice": (EQUAL, EQUAL, EQUAL),
    "held cut and converted": (EQUAL, EQUAL, EQUAL),
    "held cut by a helper that is given": (EQUAL, EQUAL, EQUAL),
    "held cut by a field of bits": (EQUAL, DIVERGES, EQUAL),
    **dict.fromkeys(UNKNOWN_CUTS, (EQUAL, EQUAL, EQUAL)),
}
EACH_BIT = "each entry is seen, not each bit of each entry"
NOTHING_AFTER = "Nothing after that is compared, and the case never counts among those that a verdict needs."
IN_A_STRUCTURE = "Nor is a cut kept in an array of the stack, or in a structure whose address goes to a helper"
LIMITS = {
    "value stored behind guards": ("no case unites the four equalities", "stored behind several rare equalities, may never be compared, even through pointers"),
    "loop that ends": ("the million turns of the C outlast the replay", "With real callees, nothing is named: the two other modes are needed."),
    "table of masks of a quotient": ("the rank that shows the false bit comes from a division, and the line excuses it", EACH_BIT),
    "undefined after a branch": ("the false value is written after the undefined read", NOTHING_AFTER),
    "undefined at an index": ("the false value is written after the undefined read", NOTHING_AFTER),
    "wide mask of a quotient": ("with real callees, no drawn quotient holds the thirteenth bit alone", "one bit too wide or too narrow, on an argument or an answer, or after a division"),
    "held cut of a nested field": ("the narrow field is written by a helper", IN_A_STRUCTURE),
    "held cut of a returned value": ("the field that receives the cut is written by a helper", IN_A_STRUCTURE),
    "held cut by a mask": ("the field that receives the cut is written by a helper", IN_A_STRUCTURE),
    "held cut twice": ("the field that receives the cut is written by a helper", IN_A_STRUCTURE),
    "held cut and converted": ("the field that receives the cut is written by a helper", IN_A_STRUCTURE),
    "held cut by a helper that is given": ("the field that receives the cut is written by a helper", IN_A_STRUCTURE),
    "held cut by a field of bits": ("the field that receives the cut is written by a helper", IN_A_STRUCTURE),
    **dict.fromkeys(UNKNOWN_CUTS, ("the field that receives the cut is written by a helper", IN_A_STRUCTURE)),
}
SEEN_IN_NO_MODE = (
    "value stored behind guards",
    "table of masks of a quotient", "undefined after a branch", "undefined at an index",
    "held cut of a nested field", "held cut of a returned value", "held cut by a mask",
    "held cut twice", "held cut and converted", "held cut by a helper that is given",
    *UNKNOWN_CUTS,
)
