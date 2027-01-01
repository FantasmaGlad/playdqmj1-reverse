from __future__ import annotations

import contextlib
import gzip
import io
import json
import os
import subprocess
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.needs import bench_only

try:
    from bench.checks import Remark
    from bench.cli import main
    from bench.judge import PLANS, Judge
    from bench.results import Results
    from bench.search import Findings
    from bench.workers import LATE, STOPPED, each_apart
    from tests.sample import VARIABLE, Sample
except ModuleNotFoundError:
    VARIABLE, Sample = 0, None

ORIGINAL = f"""
.type clamp, %function
clamp:
    ldr r1, =variable
    ldr r2, [r1]
    cmp r0, r2
    movgt r0, r2
    str r0, [r1, #4]
    bx lr
    .ltorg
.type lonely, %function
lonely:
    ldr r0, [r0]
    bx r0
.set variable, {VARIABLE:#x}
"""
FLOWS = {
    "clamp": {"arguments": ["r0"], "reads": [VARIABLE], "writes": [VARIABLE + 4]},
    "lonely": {"arguments": ["r0"]},
}
CLAMP = "extern int variable[2];\nint clamp(int v);\nint clamp(int v)\n{\n\tvariable[1] = v %s variable[0] ? variable[0] : v;\n\treturn variable[1];\n}\n"
GUARDED = """
.type guarded, %function
guarded:
    push {r4, r7, lr}
    mov r4, #0
    cmp r0, #5
    movgt r7, r0
    movgt r4, #1
    mov r0, #0
    cmp r4, #1
    moveq r0, r7
    pop {r4, r7, pc}
.type calls, %function
calls:
    push {r4, lr}
    bl guarded
    add r0, r0, #1
    pop {r4, pc}
"""
CALLS = "int guarded(int a);\nint calls(int a);\nint calls(int a)\n{\n\treturn guarded(a) + 1;\n}\n"
GUARDS = "int guarded(int a);\nint guarded(int a)\n{\n\treturn a > 5 ? a : %d;\n}\n"
QUICK = ("--cases", "600", "--jobs", "2")
WORDS = {} if Sample is None else {LATE: "LATE", STOPPED: "STOPPED"}


@bench_only
class Commands(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = sample = Sample(self)
        sample.original(ORIGINAL, FLOWS, {"variable": VARIABLE})
        sample.ours(CLAMP % ">")
        folder = sample.root / "states/first"
        folder.mkdir(parents=True)
        for name, (_, content) in zip(("main.bin", "itcm.bin", "dtcm.bin"), sample.state.parts, strict=True):
            (folder / name).write_bytes(content)
        rom = "9c6295eb95cdb72618dae45019b3aa02aa926f74368b2f79eaaa0d6e728368a7"
        self.state = folder / "state.json"
        self.state.write_text(json.dumps({"schema": 1, "rom": rom, "modules": ["arm9", "arm9-itcm"], "origin": {}}))
        for module in ("arm9", "overlay1"):
            entries = [{"address": f"{address:#010x}", "origin": {"value": "game"}} for address in sample.functions.values()]
            (sample.map / module / "notes.json").write_text(json.dumps({"entries": entries if module == "arm9" else []}))

    def run_main(self, action: str, *arguments: str, tree: bool = True) -> tuple[int, str, str]:
        sample = self.sample
        places = ["--map", str(sample.map), "--images", str(sample.images), "--states", str(sample.root / "states")]
        if tree:
            places += ["--tree", str(sample.tree)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main([action, *arguments, *places])
            except SystemExit as stop:
                code = int(stop.code or 0)
        return code, out.getvalue(), err.getvalue()

    def prove(self, *arguments: str) -> tuple[int, list[dict]]:
        code, out, _ = self.run_main("prove", *QUICK, "--json", *arguments)
        return code, json.loads(out)["reports"]

    def test_a_proof_is_kept_and_falls_when_the_code_changes(self) -> None:
        code, reports = self.prove()
        self.assertEqual((code, [each["verdict"] for each in reports]), (0, ["equal"] * 3))
        self.assertFalse(any("held" in each for each in reports))
        self.assertTrue(all(each.get("held") for each in self.prove()[1]))
        self.assertFalse(any("held" in each for each in self.prove("--fresh")[1]))
        self.assertFalse(any("held" in each for each in self.prove("--seed", "9")[1]))
        self.sample.ours(CLAMP % ">=")
        code, reports = self.prove()
        self.assertEqual((code, any("held" in each for each in reports)), (0, False))
        self.sample.ours(CLAMP % "<")
        for _ in range(2):
            code, reports = self.prove()
            self.assertEqual((code, [each["verdict"] for each in reports]), (1, ["DIVERGES"] * 3))

    @patch("bench.plans.LEAST_REAL", 60)
    def test_a_difference_outlives_a_shorter_proof(self) -> None:
        rare = "\tv += (v & variable[0]) >> 28 & v >> 3 & v >> 9 & variable[0] >> 5 & 1;\n\tvariable[1] ="
        self.sample.ours((CLAMP % ">").replace("\tvariable[1] =", rare))
        for cases, verdict in ((60, "equal"), (20_000, "DIVERGES"), (60, "DIVERGES"), (80, "DIVERGES")):
            code, out, _ = self.run_main("prove", "--mode", "simulated", "--cases", str(cases), "--json")
            report = json.loads(out)["reports"][0]
            self.assertEqual((code == 0, report["verdict"]), (verdict == "equal", verdict))
            if cases == 60 and verdict != "equal":
                self.assertIn("seen before for the same code", report["reasons"][0])
        self.sample.ours(CLAMP % ">")
        self.assertEqual(self.run_main("prove", "--mode", "simulated", "--cases", "60")[0], 0)

    def test_a_proof_belongs_to_every_number_of_its_plan(self) -> None:
        plan = PLANS["strict"]
        self.prove("--mode", "strict")
        self.assertIn("held", self.prove("--mode", "strict")[1][0])
        for name in ("most", "work"):
            changed = replace(plan, budget=replace(plan.budget, **{name: getattr(plan.budget, name) + 40_000_000}))
            with self.subTest(name=name), patch.dict("bench.plans.PLANS", {"strict": changed}):
                self.assertNotIn("held", self.prove("--mode", "strict")[1][0])
            self.prove("--mode", "strict")

    def test_a_failure_of_the_same_plan_takes_the_proof_away(self) -> None:
        self.prove("--mode", "simulated")
        with patch("bench.judge.Search.run", side_effect=lambda _budget: Findings(valid=3)):
            code, reports = self.prove("--mode", "simulated", "--fresh")
        self.assertEqual((code, reports[0]["verdict"]), (1, "SHORT"))
        self.assertNotIn("held", self.prove("--mode", "simulated")[1][0])

    def test_a_proof_belongs_to_its_state_and_to_its_map(self) -> None:
        self.prove("--mode", "simulated")
        flow = self.sample.map / "arm9/flow.json"
        given = json.loads(flow.read_text())
        given["functions"][0]["uncertain_arguments"] = [{"argument": "r3", "reason": "stack slot"}]
        main = self.state.with_name("main.bin")
        memory = bytearray(main.read_bytes())
        memory[0x300000] ^= 1
        for change in (lambda: flow.write_text(json.dumps(given)), lambda: main.write_bytes(memory)):
            self.assertIn("held", self.prove("--mode", "simulated")[1][0])
            change()
            self.assertNotIn("held", self.prove("--mode", "simulated")[1][0])

    def test_a_result_falls_with_every_file_of_the_map(self) -> None:
        self.run_main("mutants")
        answers = self.sample.tree / "build/proof/results/arm9/0x02000000.faults.json"
        for path in [self.sample.map / module / f"{name}.json" for module in ("arm9", "overlay0") for name in ("facts", "flow", "accesses")]:
            self.prove("--mode", "simulated")
            self.assertIn("held", self.prove("--mode", "simulated")[1][0])
            self.assertIn("held", json.loads(self.run_main("mutants", "--json")[1])["reports"][0])
            before = json.loads(answers.read_bytes())["of"]
            path.write_text(path.read_text() + "\n")
            with self.subTest(path=path.relative_to(self.sample.map)):
                self.assertNotIn("held", self.prove("--mode", "simulated")[1][0])
                self.assertNotIn("held", json.loads(self.run_main("mutants", "--json")[1])["reports"][0])
                self.assertNotEqual(json.loads(answers.read_bytes())["of"], before)

    def test_a_difference_is_forgotten_when_its_plan_passes_on_another_map(self) -> None:
        self.sample.ours(CLAMP % "<")
        self.assertEqual(self.prove("--mode", "simulated")[0], 1)
        path = self.sample.map / "arm9/flow.json"
        path.write_text(path.read_text() + "\n")
        with patch("bench.judge.Search.run", side_effect=lambda _budget: Findings(valid=600)), patch("bench.judge.holes_of", return_value=[]):
            self.assertEqual(self.prove("--mode", "simulated", "--seed", "9")[1][0]["verdict"], "DIVERGES")
            self.assertEqual(self.prove("--mode", "simulated")[1][0]["verdict"], "equal")

    def test_only_the_whole_plan_makes_evidence(self) -> None:
        self.print_fingerprints()
        self.run_main("prove", "--mode", "simulated", "--cases", "5")
        self.run_main("prove", "--mode", "strict", "--cases", "1")
        self.run_main("prove", "--mode", "real", "--cases", "600")
        self.run_main("mutants")
        code, out, _ = self.run_main("record")
        self.assertEqual(code, 1)
        self.assertIn("no passing result of the whole plan for simulated, strict, real\n", out)
        self.assertEqual([(len(plan.seeds), plan.budget.cases, plan.least) for plan in PLANS.values()],
                         [(4, 10_000, 10_000), (4, 2_000, 2_000), (1, 10_000, 500)])

    def test_a_refused_callee_forbids_equal(self) -> None:
        flows = FLOWS | {"lonely": FLOWS["lonely"] | {"arguments": ["r0", "r1"]}}
        original = ORIGINAL.replace("    str r0, [r1, #4]\n    bx lr", "    str r0, [r1, #4]\n    b lonely")
        self.sample.original(original, flows, {"variable": VARIABLE})
        self.state.with_name("main.bin").write_bytes(self.sample.state.parts[0][1])
        self.sample.ours("int lonely(int v);\n" + (CLAMP % ">").replace("return variable[1]", "return lonely(variable[1])"))
        self.assertEqual({each["verdict"] for each in self.prove("--mode", "simulated")[1]}, {"PROTOTYPE"})

    def guard(self, *unusual: str) -> None:
        flows = {"guarded": {"arguments": ["r0"], "unusual_registers": [*unusual]}, "calls": {"arguments": ["r0"]}}
        self.sample.original(GUARDED, flows)
        self.state.with_name("main.bin").write_bytes(self.sample.state.parts[0][1])
        self.sample.ours(CALLS)
        self.sample.ours(GUARDS % 0, "game/guards.c")

    def test_a_register_that_no_case_reads_is_cleared_and_told(self) -> None:
        self.guard("r7")
        code, out, _ = self.run_main("check")
        self.assertEqual((code, "error: PROTOTYPE guarded: r7 read before being written" in out), (1, True))
        code, reports = self.prove("calls")
        self.assertEqual((code, {each["verdict"] for each in reports}), (1, {"PROTOTYPE"}))
        code, reports = self.prove()
        self.assertEqual((code, {each["verdict"] for each in reports}, len(reports)), (0, {"equal"}, 6))
        out = self.run_main("prove", *QUICK, "guarded")[1]
        self.assertEqual((out.count("(held)"), out.count("1 registers cleared: r7")), (3, 2))
        code, out, _ = self.run_main("check")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"note: CLEARED guarded: r7 looks read before being written, none of \d{4} cases reads it so\n")
        self.guard("r7", "r8")
        self.assertEqual(self.run_main("check")[0], 1)

    def test_only_a_proof_that_followed_the_registers_clears_them(self) -> None:
        self.guard("r7")
        self.sample.ours(GUARDS % 1, "game/guards.c")
        self.assertEqual({each["verdict"] for each in self.prove("guarded")[1]}, {"DIVERGES"})
        self.assertEqual(self.run_main("check", "guarded")[0], 1)
        self.sample.ours(GUARDS % 0, "game/guards.c")
        self.prove("guarded")
        self.assertEqual(self.run_main("check", "guarded")[0], 0)
        for path in Results(self.sample.bench()).folder.rglob("*.simulated.json"):
            row = json.loads(path.read_text())
            del row["report"]["unread"]
            path.write_text(json.dumps(row))
        self.assertEqual(self.run_main("check", "guarded")[0], 1)
        self.assertNotIn("held", self.prove("--mode", "simulated", "guarded")[1][0])
        self.assertEqual(self.run_main("check", "guarded")[0], 0)

    def test_what_did_not_run_is_not_a_success(self) -> None:
        code, reports = self.prove("--within", "0")
        self.assertEqual((code, {each["verdict"] for each in reports}), (1, {"WAITING"}))

    def test_a_handful_of_cases_is_never_equal(self) -> None:
        for cases, verdict in ((1, "SHORT"), (499, "SHORT"), (500, "equal")):
            code, out, _ = self.run_main("prove", "--mode", "simulated", "--mode", "strict", "--cases", str(cases), "--json")
            with self.subTest(cases=cases):
                self.assertEqual((code == 0, {each["verdict"] for each in json.loads(out)["reports"]}), (verdict == "equal", {verdict}))

    def test_a_function_that_never_ends_in_time_leaves_their_turn_to_the_others(self) -> None:
        second = ".type second, %function\nsecond:\n    add r0, r0, #1\n    bx lr\n.set"
        self.sample.original(ORIGINAL.replace(".set", second), FLOWS | {"second": {"arguments": ["r0"]}}, {"variable": VARIABLE})
        self.state.with_name("main.bin").write_bytes(self.sample.state.parts[0][1])
        self.sample.ours((CLAMP % ">") + "int second(int v);\nint second(int v)\n{\n\treturn v + 1;\n}\n")
        play = Judge.play

        def endless(judge: Judge, name: str, *rest: object) -> object:
            if name == "clamp":
                time.sleep(600)
            return play(judge, name, *rest)

        with patch.object(Judge, "play", endless):
            for told in ({"clamp": "STOPPED", "second": "LATE"}, {"clamp": "STOPPED", "second": "equal"}, {"clamp": "STOPPED", "second": "equal"}):
                _, out, _ = self.run_main("prove", "--mode", "strict", "--jobs", "1", "--within", "8", "--json")
                words = {each["name"]: each["verdict"] if each["verdict"] == "equal" else WORDS[each["reasons"][0]] for each in json.loads(out)["reports"]}
                self.assertEqual(words, told)

    def test_a_function_that_fails_leaves_its_turn_to_the_others(self) -> None:
        bench = self.sample.bench()
        results = Results(bench)
        self.sample.ours(CLAMP % "<")
        self.prove("--mode", "strict")
        self.assertEqual(results.tries("clamp", "strict"), 1)
        self.prove("--mode", "strict")
        self.assertEqual(results.tries("clamp", "strict"), 2)
        self.sample.ours(CLAMP % ">")
        self.prove("--mode", "strict")
        self.assertEqual(results.tries("clamp", "strict"), 0)

    def test_a_refused_prototype_forbids_equal(self) -> None:
        self.sample.ours(CLAMP.replace("int clamp(int v)", "void clamp(int v)").replace("\treturn variable[1];\n", "") % ">")
        self.assertEqual({each["verdict"] for each in self.prove("--mode", "simulated")[1]}, {"equal"})
        self.sample.original(ORIGINAL, FLOWS | {"clamp": FLOWS["clamp"] | {"result_read": "yes"}}, {"variable": VARIABLE})
        code, reports = self.prove("--mode", "simulated")
        self.assertEqual((code, [each["verdict"] for each in reports]), (1, ["PROTOTYPE"]))
        self.assertEqual(self.run_main("check")[0], 1)

    def test_the_wrong_words_are_a_misuse(self) -> None:
        for arguments in (("prove", "nobody"), ("prove", "--module", "overlay1"), ("shrink",), ("prove", "--jobs", "0"), ("polish",)):
            with self.subTest(arguments=arguments):
                expected = 2 if arguments != ("shrink",) else 0
                self.assertEqual(self.run_main(*arguments)[0], expected)

    def test_a_state_of_another_rom_is_refused(self) -> None:
        given = json.loads(self.state.read_text())
        for change in ({"rom": "0" * 64}, {"schema": 2}, {"modules": ["overlay0", "overlay1"]}, {"modules": ["overlay0"]}):
            self.state.write_text(json.dumps(given | change))
            with self.subTest(change=change):
                code, _, err = self.run_main("prove", *QUICK)
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("error: "))

    def test_mutants_are_refused_and_a_survivor_is_named(self) -> None:
        code, out, _ = self.run_main("mutants", "--count", "12", "--json")
        report = json.loads(out)["reports"][0]
        lost = [each for each in report["reasons"] if "becomes" in each]
        self.assertEqual(report["planted"], report["refused"] + report["equivalent"] + len(lost))
        self.assertEqual(code, 1 if lost else 0)
        self.assertGreaterEqual(report["refused"], 8)
        self.assertEqual(json.loads(self.run_main("mutants", "--count", "12", "--json")[1])["reports"][0]["refused"], report["refused"])
        late = json.loads(self.run_main("mutants", "--seed", "5", "--within", "0", "--json")[1])["reports"][0]
        self.assertEqual(late["verdict"], "WAITING")

    def planted(self, name: str, *arguments: str) -> dict:
        return json.loads(self.run_main("mutants", name, "--json", *arguments)[1])["reports"][0]

    def test_a_fault_is_planted_in_the_functions_of_the_headers(self) -> None:
        whole = (CLAMP % ">").replace("int clamp(int v);\n", "").replace("int clamp(", "static inline int clamped(")
        self.sample.write("include/lib/clamped.h", whole)
        self.sample.write("include/lib/held.h", '#include "clamped.h"\n')
        self.sample.ours('#include "lib/held.h"\nint clamp(int v);\nint clamp(int v)\n{\n\treturn clamped(v);\n}\n')
        report = self.planted("clamp")
        self.assertGreaterEqual(report["refused"], 8)
        lost = [each for each in report["reasons"] if "becomes" in each]
        self.assertTrue(all("include/lib/clamped.h:" in each for each in lost), lost)
        self.assertEqual(report["planted"], report["refused"] + report["equivalent"] + len(lost))

    def test_a_function_whose_body_is_in_no_file_is_partial(self) -> None:
        made = "#define MADE(name) int name(int v) { variable[1] = v > variable[0] ? variable[0] : v; return variable[1]; }\n"
        self.sample.ours(f"extern int variable[2];\nint clamp(int v);\n{made}MADE(clamp)\n")
        code, out, _ = self.run_main("mutants", "--count", "1", "--json")
        report = json.loads(out)["reports"][0]
        self.assertEqual((code, report["verdict"]), (1, "PARTIAL"))
        self.assertIn("no fault is planted in clamp: its body is in no file of the object", report["reasons"])

    def test_a_function_without_a_place_for_a_fault_is_told(self) -> None:
        self.sample.ours("int lonely(int (**at)(void));\nint lonely(int (**at)(void))\n{\n\treturn (*at)();\n}\n")
        report = self.planted("lonely")
        self.assertEqual((report["verdict"], report["planted"], report["sites"]), ("SHORT", 0, 0))
        self.assertRegex(report["reasons"][0], r"^no place for a fault, in \d+ instructions$")
        self.sample.ours("void lonely(void);\nvoid lonely(void)\n{\n}\n")
        report = self.planted("lonely")
        self.assertEqual((report["verdict"], report["note"]), ("equal", "no place for a fault, in 1 instructions"))
        self.assertIn(", no place for a fault, in 1 instructions", self.run_main("mutants", "lonely")[1])

    def test_a_survivor_is_named(self) -> None:
        text = "extern int variable[2];\nint clamp(int v);\nint clamp(int v)\n{\n\tint last = variable[0];\n\tint kept = v;\n\n"
        text += "\tif (v > last)\n\t\tkept = last;\n\tif (last == 0x7fffffff)\n\t\tkept = v;\n\tvariable[1] = kept;\n\treturn kept;\n}\n"
        self.sample.ours(text)
        code, out, _ = self.run_main("mutants", "--count", "40", "--json", "--jobs", "4")
        report = json.loads(out)["reports"][0]
        self.assertEqual((code, report["verdict"]), (1, "PARTIAL"))
        marks = [each.split()[3].rstrip(",") for each in report["reasons"]]
        self.assertTrue(marks)
        self.assertTrue(all(each.startswith("survived: mutant clamp ") for each in report["reasons"]), report["reasons"])
        lines = sorted({f"mutant clamp {mark} : the last value is never reached\n" for mark in marks})
        self.sample.write("rom/eur/justified.txt", "".join(lines))
        code, out, _ = self.run_main("mutants", "--count", "40", "--json")
        excused = json.loads(out)["reports"][0]
        self.assertEqual((code, excused["verdict"]), (0, "equal"), excused["reasons"])
        self.assertEqual((excused["equivalent"], excused["justified"]), (report["equivalent"] + len(marks), len(lines)))
        self.assertEqual(excused["planted"], excused["refused"] + excused["equivalent"])
        self.assertLessEqual(excused["planted"], excused["sites"])
        self.sample.write("rom/eur/justified.txt", "".join([f"mutant clamp {'0' * 16} : it was so before\n", *lines]))
        code, out, _ = self.run_main("mutants", "--count", "40", "--json")
        self.assertEqual((code, json.loads(out)["reports"][0]["reasons"]), (1, [f"mutant clamp {'0' * 16} is justified and excuses no survivor"]))

    def test_a_change_of_the_common_program_is_a_change_of_the_function(self) -> None:
        text = "void put(int *to, int v);\n" + (CLAMP % ">").replace("\tvariable[1] = v", "\tint kept = v").replace("return variable[1]", "put(&variable[1], kept);\n\treturn kept")
        self.sample.ours(text)
        self.sample.ours("void put(int *to, int v);\nvoid put(int *to, int v)\n{\n\t*to = v;\n}\n", "lib/put.c")
        self.assertEqual({each["verdict"] for each in self.prove()[1]}, {"equal"})
        self.assertTrue(all(each.get("held") for each in self.prove()[1]))
        self.sample.ours("void put(int *to, int v);\nvoid put(int *to, int v)\n{\n\t*to = v + 1;\n}\n", "lib/put.c")
        code, reports = self.prove()
        self.assertEqual((code, {each["verdict"] for each in reports}), (1, {"DIVERGES"}))

    def print_fingerprints(self, **changes: str) -> None:
        bench = self.sample.bench()
        row = {"object": bench.program.unit("clamp").closure("clamp").fingerprint, "interface": "1" * 64} | changes
        self.sample.write("fingerprints.json", json.dumps({"schema": 1, "functions": [{"name": "clamp", **row}]}))

    def test_faults_are_judged_again_when_a_justification_changes(self) -> None:
        self.run_main("mutants")
        answers = self.sample.tree / "build/proof/results/arm9/0x02000000.faults.json"
        before = json.loads(answers.read_bytes())["of"]
        self.sample.write("rom/eur/justified.txt", "strict clamp variable+0x0 0x02000008 : nobody writes it\n")
        _, out, _ = self.run_main("mutants", "--json")
        self.assertNotIn("held", json.loads(out)["reports"][0])
        self.assertNotEqual(json.loads(answers.read_bytes())["of"], before)

    def test_a_handful_of_faults_is_not_enough(self) -> None:
        code, out, _ = self.run_main("mutants", "--count", "2", "--json")
        report = json.loads(out)["reports"][0]
        self.assertEqual((code, report["verdict"], report["refused"]), (1, "PARTIAL", 2))
        self.assertRegex(report["reasons"][-1], "2 faults judged, 10 needed")

    def test_the_evidence_is_the_same_twice_and_holds_no_value(self) -> None:
        path = self.sample.tree / "proof/arm9.json"
        self.print_fingerprints()
        self.assertEqual(self.run_main("record")[0], 1)
        self.assertEqual(self.run_main("prove")[0], 0)
        _, out, _ = self.run_main("mutants", "--json")
        self.assertEqual(json.loads(out)["tally"], {"equal": 1})
        self.sample.write("fingerprints.json", '{"schema": 1, "functions": []}')
        self.assertIn("make fingerprints does not print it", self.run_main("record")[1])
        self.assertEqual(json.loads(path.read_bytes())["entries"], [])
        self.sample.write("fingerprints.json", '{"fingerprints": {}}')
        self.assertEqual(self.run_main("record")[0], 1)
        self.print_fingerprints()
        self.assertEqual(self.run_main("record")[0], 0)
        first = path.read_bytes()
        entry = json.loads(first)["entries"][0]
        self.assertEqual((json.loads(first)["schema"], entry["undefined"], entry["endless"]), (2, 0, 0))
        self.assertEqual((entry["interface"], entry["verdict"], entry["reviewed"]), ("1" * 64, "equal", None))
        self.assertEqual(entry["mutants"]["planted"], entry["mutants"]["sites"])
        self.run_main("prove", "--fresh")
        self.run_main("record")
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(self.run_main("check")[0], 0)
        self.assertNotIn(b"seconds", first)
        self.assertNotIn(f"{VARIABLE:#010x}".encode(), first)
        reviewed = json.loads(first)
        reviewed["entries"][0]["reviewed"] = entry["object"]
        path.write_text(json.dumps(reviewed))
        self.run_main("record")
        self.assertEqual(json.loads(path.read_bytes())["entries"][0]["reviewed"], entry["object"])
        reviewed["entries"][0]["object"] = "2" * 64
        path.write_text(json.dumps(reviewed))
        self.run_main("record")
        self.assertIsNone(json.loads(path.read_bytes())["entries"][0]["reviewed"])
        refused = Remark("RESULT", "clamp", "a caller reads r1", True)
        with patch("bench.record.remarks_on", return_value=[refused]):
            self.assertEqual(self.run_main("record")[0], 1)
        self.assertEqual(json.loads(path.read_bytes())["entries"][0]["verdict"], "PROTOTYPE")
        self.sample.ours(CLAMP % "<=")
        self.assertIn("STALE clamp", self.run_main("check")[1])

    def test_the_evidence_counts_what_is_seen_only_before_a_cut(self) -> None:
        path, held = self.sample.tree / "proof/arm9.json", Results.held
        self.print_fingerprints()
        self.run_main("prove")
        self.run_main("mutants")

        def cut(results: Results, *asked: object) -> dict | None:
            report = held(results, *asked)
            return report and report | {"undefined": ["a", "b"], "endless": ["c"]}

        with patch("bench.record.Results.held", cut):
            self.assertEqual(self.run_main("record")[0], 0)
        entry = json.loads(path.read_bytes())["entries"][0]
        self.assertEqual((entry["infeasible"], entry["undefined"], entry["endless"]), (0, 2, 1))
        other = entry | {"name": "lonely", "address": f"{self.sample.functions['lonely']:#010x}"}
        path.write_text(json.dumps({"schema": 1, "module": "arm9", "entries": [entry | {"reviewed": entry["object"]}, other]}))
        self.sample.ours("int lonely(void);\nint lonely(void)\n{\n\treturn 0;\n}\n", "lib/lonely.c")
        code, out, _ = self.run_main("record", "clamp")
        self.assertEqual(code, 1)
        self.assertIn("lonely: its evidence is of another schema, record it again", out)
        found = json.loads(path.read_bytes())
        self.assertEqual((found["schema"], [(each["name"], each["reviewed"]) for each in found["entries"]]), (2, [("clamp", entry["object"])]))

    def test_the_smallest_case_names_the_instruction(self) -> None:
        self.assertEqual(self.run_main("shrink", "clamp", "--cases", "300")[:2], (0, "no difference\n"))
        self.sample.ours(CLAMP % "<")
        code, out, _ = self.run_main("shrink", "clamp")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"clamp: result .*\nregisters (0x\w+ )0x0 0x0 0x0\n")
        self.assertRegex(out, r"0x02100004 written by ours at 0x026")

    def test_functions_that_no_input_can_run_are_listed(self) -> None:
        out = self.sample.root / "reach.json"
        code, _, _ = self.run_main("reach", "arm9", "--out", str(out), tree=False)
        found = json.loads(out.read_text())
        self.assertEqual((code, found["functions"]), (0, 2))
        self.assertEqual([each["address"] for each in found["never_valid"]], [f"{self.sample.functions['lonely']:#010x}"])

    def test_vectors_stay_out_of_every_repository(self) -> None:
        inside = self.sample.tree / "vectors"
        self.assertEqual(self.run_main("prove", *QUICK, "--vectors", str(inside))[0], 2)
        followed = self.sample.root / "repository"
        followed.mkdir()
        subprocess.run(["git", "init", "--quiet", str(followed)], check=True, env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull})
        self.assertEqual(self.run_main("prove", *QUICK, "--vectors", str(followed / "vectors"))[0], 2)
        contents = []
        for name in ("one", "two"):
            place = self.sample.root / name
            self.assertEqual(self.run_main("prove", *QUICK, "--mode", "simulated", "--vectors", str(place))[0], 0)
            contents.append((place / "arm9/0x02000000.jsonl.gz").read_bytes())
        self.assertEqual(contents[0], contents[1])
        rows = [json.loads(row) for row in gzip.decompress(contents[0]).splitlines()]
        self.assertEqual({address & ~3 for row in rows for address, _ in row["written"]}, {VARIABLE + 4})

    def test_a_process_that_dies_is_never_a_success(self) -> None:
        def work(rank: int) -> int:
            if rank == 1:
                os._exit(0)
            return rank * 2

        answers = {task: (answer, cause) for task, answer, cause in each_apart(work, range(3), 2)}
        self.assertEqual(answers[0], (0, ""))
        self.assertEqual(answers[2], (4, ""))
        self.assertEqual(answers[1], (None, "the process ended with code 0"))


if __name__ == "__main__":
    unittest.main()
