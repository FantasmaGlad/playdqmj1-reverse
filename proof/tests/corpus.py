from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

LOADS = {"int": "ldr r0, [r0, #4]", "u32": "ldr r0, [r0, #4]", "u16": "ldrh r0, [r0, #4]", "u8": "ldrb r0, [r0, #4]"}
HEAD = "struct s { int a; %s b; };\nint f(const struct s *p);\n"
VARIABLES = "extern volatile int variable[8];\n"
GLOBAL = VARIABLES + "int f(void);\n"
FIELD_COUNT = 100
MANY = f"struct s {{ int a; u32 b; u16 f[{FIELD_COUNT}]; }};\nint f(const struct s *p);\n"
HELD = "struct s { int a; u32 b; u32 c; u16 h; };\nint f(const struct s *p);\n"
MET = "struct m { u16 id, hp; u8 kind, state, n, turns; int ready; };\nint f(struct m *h, const struct m *g);\n"
HEADS = {"met": MET, "held": HELD, "global": GLOBAL, "many": MANY, "raw": HEAD % "u32", "word": HEAD % "u32"}
YES = "moveq r0, #1\n    movne r0, #0\n    bx lr"
DIVIDED = "ldr r1, =0xcccccccd\n    umull r2, r0, r1, r0\n    lsr r0, r0, #3"
FIELDS = "ldr r1, [r0]\n    ldr r0, [r0, #4]\n    "
TRIPLED = "ldr r0, [r0, #4]\n    add r0, r0, r0, lsl #1\n    "
WITHIN = "sub r0, r0, #3\n    cmp r0, #2\n    movls r0, #1\n    movhi r0, #0\n    bx lr"
FAR_WITHIN = "sub r0, r0, #300\n    cmp r0, #200\n    movls r0, #1\n    movhi r0, #0\n    bx lr"
HALF = "lsl r0, r0, #16\n    lsr r0, r0, #16\n    "
ROWS = 40
TABLE = "cmp r0, #40\n    movhs r0, #0\n    addlo r0, r0, r0, lsl #1\n    addlo r0, r0, #1000\n    bx lr"
FIRST = """cmp r0, #40
    movhs r0, #0
    bxhs lr
    cmp r0, #3
    add r0, r0, r0, lsl #1
    add r0, r0, #1000
    addls r0, r0, #100
    bx lr"""
TWO_WAYS = """ldr r1, [r0]
    ldr r0, [r0, #4]
    cmp r1, #0
    beq 1f
    cmp r0, #3
    movhi r0, #0
    bxhi lr
1:  """ + TABLE
SPIN = """ldr r1, =variable
    ldr r2, [r1]
    cmp r2, #5
    movne r3, #3
    bne 2f
    ldr r3, =45000
1:  ldr r2, [r1, #4]
    add r2, r2, #1
    str r2, [r1, #4]
    subs r3, r3, #1
    bne 1b
    mov r3, #7
2:  str r3, [r1, #12]
    mov r0, #1
    bx lr"""
NEVER = """ldr r1, =variable
    ldr r2, [r1]
    cmp r2, #5
    bne 2f
1:  ldr r2, [r1, #4]
    add r2, r2, #1
    str r2, [r1, #4]
    b 1b
2:  mov r0, #1
    bx lr"""
PART = """push {r4, lr}
    sub sp, sp, #8
    ldr r1, =variable
    ldr r2, [r1]
    cmp r2, #0
    strne r2, [sp]
    ldr r3, [sp]
    str r3, [r1, #4]
    clz r2, r2
    lsr r2, r2, #5
    str r2, [r1, #8]
    mov r0, #0
    add sp, sp, #8
    pop {r4, pc}"""
PICK = """sub sp, sp, #16
    ldr r1, =variable
    mov r2, #1
    str r2, [sp]
    str r2, [sp, #4]
    str r2, [sp, #8]
    and r0, r0, #3
    ldr r3, [sp, r0, lsl #2]
    str r3, [r1, #4]
    str r0, [r1, #8]
    mov r0, #0
    add sp, sp, #16
    bx lr"""
TESTS = {
    "both": "k == 3 || %sk == 25", "low": "k >= %d && k <= 5", "far": "k >= %d && k <= %d",
}


@dataclass(frozen=True)
class Pair:
    name: str
    kind: str
    original: str
    right: str
    wrong: str
    lines: tuple[str, ...] = ()

    def text(self, body: str) -> str:
        return (HEADS[self.kind] if self.kind in HEADS else HEAD % self.kind) + body

    @property
    def is_long(self) -> bool:
        return self.name.startswith("loop")

    @property
    def is_slow(self) -> bool:
        return self.is_long or self.kind == "many"


def one_of(*values: int) -> str:
    return f"cmp r0, #{values[0]}\n" + "".join(f"    cmpne r0, #{value}\n" for value in values[1:]) + "    " + YES


def body(text: str, before: str = "") -> str:
    return f"{before}int f(const struct s *p)\n{{\n{text}}}\n"


def kept(computed: str, test: str, kind: str = "u32") -> str:
    return body(f"\t{kind} k = {computed};\n\n\treturn {test};\n")


def rows(wrong: int | None = None, form: str = "%d") -> str:
    return ", ".join(form % (1000 + 3 * rank + 50 * (rank == wrong)) for rank in range(ROWS))


def _added() -> Iterator[Pair]:
    shapes = (
        ("offset", "p->b - 100", "sub r0, r0, #100\n    "), ("shifted", "p->b >> 4", "lsr r0, r0, #4\n    "), ("plain", "p->b", ""),
    )
    for name, computed, before in shapes:
        for kind in ("int", "u32", "u16", "u8"):
            if (name, kind) in (("shifted", "int"), ("shifted", "u8")):
                continue
            yield Pair(f"added {name} {kind}", kind, before + one_of(3, 25), *(kept(computed, TESTS["both"] % each) for each in ("", "k == 14 || ")))
    raw = {
        "xor": ("p->a ^ p->b", FIELDS + "eor r0, r0, r1\n    ", 25, 14), "xor constant": ("p->b ^ 0x500", "ldr r0, [r0, #4]\n    eor r0, r0, #0x500\n    ", 25, 14),
        "times": ("p->b * 3", TRIPLED, 27, 15), "combined": ("p->a * 16 + p->b", FIELDS + "add r0, r0, r1, lsl #4\n    ", 25, 14),
    }
    for name, (computed, before, last, wrong) in raw.items():
        tests = (f"k == 3 || {each}k == {last}" for each in ("", f"k == {wrong} || "))
        yield Pair(f"added {name}", "raw", before + one_of(3, last), *(kept(computed, each) for each in tests))
    switch = "\tswitch (p->b) {\n\tcase 3:\n%s\tcase 25:\n\t\treturn 1;\n\t}\n\treturn 0;\n"
    for kind in ("int", "u16", "u8"):
        yield Pair(f"added case {kind}", kind, one_of(3, 25), body(switch % ""), body(switch % "\tcase 14:\n"))
    yield Pair("added to one", "int", one_of(3), body("\treturn p->b == 3;\n"), body("\treturn p->b == 3 || p->b == 14;\n"))
    either = "\treturn p->b == 103 || %sp->b == 125;\n"
    hidden = {
        "size": ("struct q { u8 x[114]; };\n", "sizeof(struct q)"),
        "offset of": ("struct q { u8 x[114]; int y; };\n", "__builtin_offsetof(struct q, x[114])"),
        "macro": ("#define MAX(a, b) ((a) > (b) ? (a) : (b))\n", "MAX(57, 19) * 2"),
        "helper": ("static inline u32 kind(u32 row, u32 col)\n{\n\treturn row * 16 + col;\n}\n", "kind(7, 2)"),
    }
    for name, (before, value) in hidden.items():
        yield Pair(f"added {name}", "u32", one_of(103, 125), body(either % ""), body(either % f"p->b == {value} || ", before))
    two = FIELDS + "add r1, r1, #17\n    cmp r0, r1\n    " + YES
    sides = "\treturn p->b == (u32)p->a + 17%s;\n"
    yield Pair("added two fields", "raw", two, body(sides % ""), body(sides % " || p->b == (u32)p->a + 900"))


def _tables() -> Iterator[Pair]:
    pick = "static int pick(const u16 *t, u32 v)\n{\n\treturn t[v];\n}\n"
    guard = "\t%s t[40] = { %s };\n\n\tif (p->b >= 40)\n\t\treturn 0;\n%s\treturn %s;\n"
    fixed, narrowed = "static const u16", "\tif (p->b < 4)\n\t\treturn t[p->b] + 100;\n"
    first = "\tif (p->b <= 3)\n\t\treturn p->b * 3 + 1100;\n"
    either = "\tstatic const u16 t[40] = { %s };\n\n\tif (p->a) {\n\t\tif (p->b > 3)\n\t\t\treturn 0;\n\t} else if (p->b >= 40) {\n\t\treturn 0;\n\t}\n\treturn t[p->b];\n"
    copied = "\tstatic const u16 t[40] = { %s };\n\tconst u16 *at = t;\n\n\tif (p->b >= 40)\n\t\treturn 0;\n\tfor (u32 i = p->b; i; i--)\n\t\tat++;\n\treturn *at;\n"
    cells = "\tstatic const struct { %s } t[40] = { %s };\n\n\tif (p->b >= 40)\n\t\treturn 0;\n\treturn %s;\n"
    folded = "\tstatic const u16 t[10][4] = { %s };\n\n\tif (p->b >= 40)\n\t\treturn 0;\n\treturn t[p->b >> 2][p->b & 3];\n"
    cases = "\tswitch (p->b) {\n%s\t}\n\treturn 0;\n"

    def pair(name: str, original: str, make: str, lines: tuple[str, ...] = (), kind: str = "u32", before: str = "") -> Pair:
        return Pair(f"table {name}", kind, original, *(body(make.replace("ROWS", rows(wrong)), before) for wrong in (None, 37)), lines)

    yield pair("static", TABLE, guard % (fixed, "ROWS", "", "t[p->b]"))
    yield pair("static helper", TABLE, guard % (fixed, "ROWS", "", "pick(t, p->b)"), before=pick)
    small = [", ".join(str(100 + 2 * rank + 50 * (rank == wrong)) for rank in range(ROWS)) for wrong in (None, 37)]
    doubled, bytewise = TABLE.replace("r0, r0, r0, lsl #1", "r0, r0, r0").replace("#1000", "#100"), pick.replace("u16", "u8")
    for name, kind, read in (("", "u8", "t[p->b]"), (" constant", "const u8", "t[p->b]"), (" helper", "u8", "pick(t, p->b)")):
        told = (body(guard % (kind, each, "", read), bytewise if "pick" in read else "") for each in small)
        yield Pair(f"table stack{name}", "u32", doubled, *told, ("stack-index",))
    yield pair("narrowed", FIRST, guard % (fixed, "ROWS", narrowed, "t[p->b]"), ("entry-",))
    for kind in ("u16", "u32"):
        yield pair(f"first {kind}", FIRST, guard % (fixed, "ROWS", first, "t[p->b]"), ("entry-",), kind)
    yield pair("two ways", TWO_WAYS, either % "ROWS", ("entry-",), "raw")
    yield pair("walked", TABLE, copied % "ROWS", ("entry-",))
    whole = (cells % ("int x, y, z;", "%s", "t[p->b].y"), "{ 7, %d, 9 }"), (cells % ("short x, y;", "%s", "t[p->b].y + t[p->b].x"), "{ 0, %d }")
    for name, (text, form) in zip(("of three", "of two"), whole, strict=True):
        yield Pair(f"table {name}", "u32", TABLE, *(body(text % rows(wrong, form)) for wrong in (None, 37)), ("byte-", "entry-"))
    values = [[f"{1000 + 3 * rank + 50 * (rank == wrong)}" for rank in range(ROWS)] for wrong in (None, 37)]
    folds = [", ".join("{ " + ", ".join(each[at : at + 4]) + " }" for at in range(0, ROWS, 4)) for each in values]
    yield Pair("table folded", "u32", TABLE, *(body(folded % each) for each in folds))
    told = ["".join(f"\tcase {rank}:\n\t\treturn {value};\n" for rank, value in enumerate(each)) for each in values]
    yield Pair("table of cases", "int", TABLE, *(body(cases % each) for each in told))


def _ranges() -> Iterator[Pair]:
    for kind in ("u32", "u16"):
        yield Pair(f"low end divided {kind}", kind, f"{DIVIDED}\n    {WITHIN}", *(kept("p->b / 10", TESTS["low"] % low) for low in (3, 2)))
    switch = "\tswitch (p->b / 10) {\n\tcase %d ... 5:\n\t\treturn 1;\n\t}\n\treturn 0;\n"
    yield Pair("low end of cases", "u32", f"{DIVIDED}\n    {WITHIN}", body(switch % 3), body(switch % 2))
    yield Pair("low end shifted", "u32", f"lsr r0, r0, #4\n    {WITHIN}", *(kept("p->b >> 4", TESTS["low"] % low) for low in (3, 2)))
    yield Pair("low end of a sum", "raw", f"{FIELDS}add r0, r0, r1\n    {FAR_WITHIN}", *(kept("p->a + p->b", TESTS["far"] % (low, 500)) for low in (300, 299)))
    yield Pair("low end of a product", "raw", TRIPLED + FAR_WITHIN.replace("#200", "#201"), *(kept("p->b * 3", TESTS["far"] % (low, 501)) for low in (300, 297)))
    clamped = f"{DIVIDED}\n    cmp r0, #2\n    movlo r0, #2\n    bx lr"
    yield Pair("clamped", "u32", clamped, kept("p->b / 10", "k < 2 ? 2 : k"), kept("p->b / 10", "k < 3 ? 3 : k"))
    skipped = f"{DIVIDED}\n    cmp r0, #30\n    addlo r0, r0, #1\n    bx lr"
    yield Pair("skipped", "u32", skipped, kept("p->b / 10", "k < 30 ? k + 1 : k"), kept("p->b / 10", "k < 30 && k != 17 ? k + 1 : k"))
    masks = "\tstatic const u32 t[4] = { 8, 16, %s, 64 };\n\n\tif ((u32)p->a >= 4 || p->b >= 32)\n\t\treturn 0;\n\treturn t[p->a] >> p->b & 1;\n"
    looked = FIELDS + "cmp r1, #4\n    cmplo r0, #32\n    movhs r0, #0\n    bxhs lr\n    add r1, r1, #3\n    cmp r0, r1\n    " + YES
    yield Pair("table of masks", "raw", looked, body(masks % "32"), body(masks % "32 | 1 << 17"))
    quotient = masks.replace("\n\tif", "\tu32 k = p->b / 10;\n\n\tif").replace("|| p->b", "|| k").replace(">> p->b", ">> k")
    divided = looked.replace("    cmp r1, #4", "    " + DIVIDED.replace("r1", "r3") + "\n    cmp r1, #4")
    yield Pair("table of masks of a quotient", "raw", divided, body(quotient % "32"), body(quotient % "32 | 1 << 17"), ("unswept",))
    zero = f"{DIVIDED}\n    lsls r0, r0, #20\n    {YES}"
    yield Pair("wide mask of a quotient", "u32", zero, *(kept("p->b / 10", f"(k & {mask}) == 0") for mask in ("0xfff", "0x1fff")))
    yield Pair("wide mask", "u32", "lsls r0, r0, #20\n    " + YES, body("\treturn (p->b & 0xfff) == 0;\n"), body("\treturn (p->b & 0x1fff) == 0;\n"))


def _cut() -> Iterator[Pair]:
    whole = "\treturn p->b == 14;\n"
    for kind in ("u16", "u8", "s16"):
        yield Pair(f"cut to {kind}", "u32", one_of(14), body(whole), kept("p->b", "k == 14", kind))
    yield Pair("cut in a chain", "u32", one_of(3, 25), *(kept("p->b", "k == 3 || k == 25", kind) for kind in ("u32", "u16")))
    helper = "static inline bool is_kind(%s k)\n{\n\treturn k == 14;\n}\n"
    yield Pair("cut by a helper", "u32", one_of(14), *(body("\treturn is_kind(p->b);\n", helper % kind) for kind in ("u32", "u16")))
    apart = helper.replace("inline", "__attribute__((noipa))")
    yield Pair("cut by a call", "u32", one_of(14), *(body("\treturn is_kind(p->b);\n", apart % kind) for kind in ("u32", "u16")))
    switch = "\tswitch (%s) {\n\tcase 3:\n\tcase 9:\n\tcase 25:\n\t\treturn 1;\n\t}\n\treturn 0;\n"
    yield Pair("cut in a switch", "u32", one_of(3, 9, 25), body(switch % "p->b"), body(switch % "(u16)p->b"))
    dense = "\tswitch (%s) {\n" + "".join(f"\tcase {rank}:\n\t\treturn {1000 + 3 * rank};\n" for rank in range(ROWS)) + "\t}\n\treturn 0;\n"
    yield Pair("cut in a table of cases", "u32", TABLE, body(dense % "p->b"), body(dense % "(u16)p->b"))
    yield Pair("cut forgotten", "u32", HALF + one_of(14), body("\treturn (u16)p->b == 14;\n"), body(whole))
    yield Pair("cut forgotten at the load", "u16", one_of(14), body("\treturn *(const u16 *)&p->b == 14;\n"), body("\treturn *(const u32 *)&p->b == 14;\n"))
    yield Pair("cut of a byte forgotten", "u32", "and r0, r0, #255\n    " + one_of(14), body("\treturn (u8)p->b == 14;\n"), body(whole))
    yield Pair("cut in a switch forgotten", "u32", HALF + one_of(3, 9, 25), body(switch % "(u16)p->b"), body(switch % "p->b"))
    stacked = "sub sp, sp, #8\n    strh r0, [sp, #4]\n    ldrh r0, [sp, #4]\n    add sp, sp, #8\n    "
    yield Pair("cut on the stack forgotten", "u32", stacked + one_of(14), body("\treturn (u16)p->b == 14;\n"), body(whole))
    held = "sub sp, sp, #8\n    str r0, [sp, #4]\n    ldrh r0, [sp, #4]\n    add sp, sp, #8\n    "
    yield Pair("cut read on the stack forgotten", "u32", held + one_of(14), body("\treturn (u16)p->b == 14;\n"), body(whole))
    yield Pair("cut before a zero", "u32", "cmp r0, #0\n    " + YES, body("\treturn !p->b;\n"), body("\treturn !(u16)p->b;\n"))
    yield Pair("cut of a sum", "raw", FIELDS + "add r0, r0, r1\n    " + one_of(14), *(kept("p->a + p->b", "k == 14", kind) for kind in ("u32", "u16")))
    yield Pair("cut of a quotient", "u32", f"{DIVIDED}\n    {one_of(14)}", *(kept("p->b / 10", "k == 14", kind) for kind in ("u32", "u16")))
    signed = "lsl r0, r0, #16\n    asr r0, r0, #16\n    cmn r0, #5\n    " + YES
    yield Pair("cut with a sign forgotten", "int", signed, body("\treturn (s16)p->b == -5;\n"), body("\treturn p->b == -5;\n"))
    yield Pair("one bit for the whole", "u32", "tst r0, #4\n    movne r0, #1\n    moveq r0, #0\n    bx lr", body("\treturn (p->b & 4) != 0;\n"), body("\treturn p->b == 4;\n"))
    yield Pair("bits left out", "u32", "tst r0, #255\n    " + YES, body("\treturn !(p->b & 255);\n"), body("\treturn !p->b;\n"))
    both = FIELDS + "cmp r0, r1\n    " + YES
    yield Pair("cut of both fields", "raw", both, body("\treturn p->b == (u32)p->a;\n"), body("\treturn (u16)p->b == (u16)p->a;\n"))
    yield Pair("cut of an argument", "word", one_of(14), "int g(u32 k);\nint g(u32 k)\n{\n\treturn k == 14;\n}\n", "int g(u32 k);\nint g(u32 k)\n{\n\treturn (u16)k == 14;\n}\n")


def _held() -> Iterator[Pair]:
    original = f"""ldr r3, [r0, #8]
    ldrh ip, [r0, #12]
    ldr r0, [r0, #4]
    {DIVIDED}
    ldr r1, =1437
    cmp r0, r1
    movne r0, #0
    addeq r0, r3, %s
    bx lr"""
    fill = "static void fill(struct q *q, const struct s *p)\n{\n\tq->%s = %s;\n%s\tq->left = p->c;\n}\n"
    test = "\tstruct q q;\n\n\tfill(&q, p);\n\tif (q.%s == 1437)\n\t\treturn q.left%s;\n\treturn 0;\n"
    nested = "struct r { %s kind; u16 more; };\nstruct q { struct r in; u32 left; };\n" + fill % ("in.kind", "p->b / 10", "\tq->in.more = p->h;\n")
    flat = "struct q { u32 kind; u32 left; };\n"
    tenth = "static %s tenth(u32 x)\n{\n\treturn x / 10;\n}\n" + flat + fill % ("kind", "tenth(p->b)", "")
    masked = flat + fill % ("kind", "p->b / 10%s", "")
    yield Pair("held cut of a nested field", "held", original % "ip", *(body(test % ("in.kind", " + q.in.more"), nested % kind) for kind in ("u32", "u16")))
    yield Pair("held cut of a returned value", "held", original % "#0", *(body(test % ("kind", ""), tenth % kind) for kind in ("u32", "u16")))
    yield Pair("held cut by a mask", "held", original % "#0", *(body(test % ("kind", ""), masked % mask) for mask in ("", " & 0xffff")))
    inline = "static inline %s tenth(u32 x)\n{\n\treturn x / 10;\n}\n"
    kept = flat + "static void fill(struct q *q, const struct s *p)\n{\n\t%s k = %s;\n\n\tq->kind = k;\n\tq->left = p->c;\n}\n"
    given = "static %s tenth(const struct s *p)\n{\n\treturn p->b / 10;\n}\nstatic int picked(const struct s *p, %s (*of)(const struct s *))\n{\n\treturn of(p);\n}\n"
    bits = "struct q { u32 kind%s; u32 left; };\n" + fill % ("kind", "p->b / 10", "")
    twice = ((inline % kind + kept % (kind, "tenth(p->b)")) for kind in ("u32", "u16"))
    converted = (kept % each for each in (("u32", "p->b / 10"), ("u16", "(u16)(p->b / 10)")))
    aimed = (given % (kind, kind) + flat + fill % ("kind", "picked(p, tenth)", "") for kind in ("u32", "u16"))
    for name, texts in (("twice", twice), ("and converted", converted), ("by a helper that is given", aimed), ("by a field of bits", (bits % each for each in ("", " : 16")))):
        yield Pair(f"held cut {name}", "held", original % "#0", *(body(test % ("kind", ""), each) for each in texts))


def _unknown() -> Iterator[Pair]:
    original = f"""ldr r3, [r0, #8]
    ldr r0, [r0, #4]
    {DIVIDED}
    ldr r1, =1437
    cmp r0, r1
    movne r0, #0
    moveq r0, r3
    bx lr"""
    shape = "%s\nstatic void fill(%s *q, const struct s *p)\n{\n%s\tq->left = p->c;\n}\nint f(const struct s *p)\n{\n\t%s q;\n\n\tfill(&q, p);\n\tif (q.%s == 1437)\n\t\treturn q.left;\n\treturn 0;\n}\n"
    plain, tenth = "struct q { %s kind; u32 left; };", "\tq->kind = p->b / 10;\n"
    setting = plain + "\n#define SET_KIND(q, x) ((q)->kind = (x))"
    typed = {
        "of a structure without a tag": ("typedef struct { %s kind; u32 left; } q_t;", "q_t"),
        "of a structure with an attribute": ("struct __attribute__((aligned(4))) q { %s kind; u32 left; };", "struct q"),
        "of a field with an attribute": ("struct q { %s kind __attribute__((aligned(4))); u32 left; };", "struct q"),
        "of a field after a pointer": ("struct q { %s *at, kind; u32 left; };", "struct q"),
    }
    for name, (made, held) in typed.items():
        yield Pair(f"unknown cut {name}", "held", original, *(shape % (made % kind, held, tenth, held, "kind") for kind in ("u32", "u16")))
    written = {
        "written between parentheses": (plain, "\tq->kind = 0;\n\t(q->kind) += p->b / 10;\n", "kind"),
        "written by a macro": (setting, "\tq->kind = 0;\n\tSET_KIND(q, p->b / 10);\n", "kind"),
        "written through an array": ("struct q { %s v[2]; u32 left; };", "\tq->v[0] = 0;\n\t*(q->v + 0) += p->b / 10;\n", "v[0]"),
    }
    for name, (made, statement, read) in written.items():
        yield Pair(f"unknown cut {name}", "held", original, *(shape % (made % kind, "struct q", statement, "struct q", read) for kind in ("u32", "u16")))
    whole = shape % (plain % "u32", "struct q", "\tq->kind = %s;\n", "struct q", "kind")
    half = "#define HALF(x) ((u16)(x))\n"
    seen = "\tu32 k = p->b / 10;\n\n\tq->kind = %s;\n"
    apart = "\tif (p->b)\n\t\t(q->kind) = p->b / 10;\n\telse\n\t\t(q->kind) = 0;\n"
    for name, before, statement in (
        ("by a variable of the type of a field", "", "\t__typeof__(p->h) k = p->b / 10;\n\n\tq->kind = k;\n"),
        ("by a type that is a pointer", "typedef const u16 *halves;\n", seen % "*(halves)&k"),
        ("by the pointer of a helper", "static u32 low(const u16 *at)\n{\n\treturn *at;\n}\n", seen % "low((const u16 *)&k)"),
        ("by the view of a structure", "struct view { u16 low; };\n", seen % "((const struct view *)&k)->low"),
    ):
        yield Pair(f"unknown cut {name}", "held", original, whole.replace("\tq->kind = %s;\n", tenth), before + whole.replace("\tq->kind = %s;\n", statement))
    yield Pair("unknown cut written between parentheses after a condition", "held", original, *(shape % (plain % kind, "struct q", apart, "struct q", "kind") for kind in ("u32", "u16")))
    for name, before, value in (("in a macro", half, "HALF(p->b / 10)"), ("by a constant type", "", "(const u16)(p->b / 10)")):
        yield Pair(f"unknown cut {name}", "held", original, whole % "p->b / 10", before + whole % value)


def _loops() -> Iterator[Pair]:
    ends = "int f(void)\n{\n\tint k = 3;\n\n\tif (variable[0] == 5) {\n%s\t\tk = %d;\n\t}\n\tvariable[3] = k;\n\treturn 1;\n}\n"
    counted = "\t\tfor (int i = 45000; i; i--)\n\t\t\tvariable[1]++;\n"
    slower = "\t\tfor (int i = 45000; i; i--) {\n\t\t\tvariable[1]++;\n\t\t\t__asm__ volatile(\"nop\\n nop\\n nop\\n nop\");\n\t\t}\n"
    faster = "\t\tint n = variable[1];\n\n\t\tfor (int i = 45000; i; i--)\n\t\t\tvariable[1] = ++n;\n"
    hangs = "\t\tint n = variable[1];\n\n\t\tfor (;;)\n\t\t\tvariable[1] = ++n;\n"
    yield Pair("loop that hangs", "global", SPIN, ends % (counted, 7), ends % (hangs, 7))
    for name, loop in (("", counted), ("slower ", slower), ("faster ", faster)):
        yield Pair(f"loop {name}then a value", "global", SPIN, ends % (loop, 7), ends % (loop, 8))
    never = "int f(void)\n{\n\tif (variable[0] == 5)\n\t\t%s\n\t\t\tvariable[1]++;\n\treturn 1;\n}\n"
    yield Pair("loop that ends", "global", NEVER, never % "for (;;)", never % "for (int i = 0; i < 1000000; i++)")


def _many() -> Iterator[Pair]:
    held = [(8 + 2 * rank, 256 + 4 * rank) for rank in range(FIELD_COUNT)]
    each = "".join(f"    ldrh r1, [r0, #{at}]\n    cmp r1, #{value}\n    addeq r2, r2, #1\n" for at, value in held)
    last = "    cmp r3, #103\n    cmpne r3, #125\n    addeq r2, r2, #1\n    mov r0, r2\n    bx lr"
    counted = "".join(f"\tn += p->f[{rank}] == {value};\n" for rank, (_, value) in enumerate(held))
    texts = (body(f"\tint n = 0;\n\n{counted}\tn += p->b == 103 || {more}p->b == 125;\n\treturn n;\n") for more in ("", "p->b == 114 || "))
    yield Pair("many fields", "many", f"ldr r3, [r0, #4]\n    mov r2, #0\n{each}{last}", *texts)


def _undefined() -> Iterator[Pair]:
    part = "int f(void)\n{\n\tvolatile int v[2];\n\tint a = variable[0];\n\n\tif (a)\n\t\tv[0] = a;\n\tvariable[1] = v[0];\n\tvariable[2] = %s;\n\treturn 0;\n}\n"
    yield Pair("undefined after a branch", "global", PART, part % "!a", part % "0")
    pick = VARIABLES + "int g(u32 i);\nint g(u32 i)\n{\n\tvolatile int v[4];\n\n\tv[0] = 1;\n\tv[1] = 1;\n\tv[2] = 1;\n\ti &= 3;\n\tvariable[1] = v[i];\n\tvariable[2] = %s;\n\treturn 0;\n}\n"
    yield Pair("undefined at an index", "word", PICK, pick % "i", pick % "i & ~(i >> 1 & i & 1)", ("stack-index",))


def _guarded() -> Iterator[Pair]:
    original = """ldrb r2, [r1, #5]
    ldrb r3, [r1, #7]
    eor r2, r2, #31
    eor r3, r3, #9
    orr r2, r2, r3
    clz r2, r2
    lsr r2, r2, #5
    ldrh r3, [r0]
    cmp r3, #156
    ldrheq r3, [r1, #2]
    ldreq r12, =999
    cmpeq r3, r12
    streq r2, [r0, #8]
    mov r0, #0
    bx lr"""
    text = "int f(struct m *h, const struct m *g)\n{\n\tint v = g->state == 31 && g->turns == 9;\n\n\tif (h->id == 156 && g->hp == 999)\n\t\th->ready = %s;\n\treturn v & 0;\n}\n"
    yield Pair("value stored behind guards", "met", original, text % "v", text % "0")


PAIRS = (*_guarded(), *_added(), *_tables(), *_ranges(), *_cut(), *_loops(), *_many(), *_undefined(), *_held(), *_unknown())
