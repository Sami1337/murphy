#!/usr/bin/env python3
# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Who tests the tests? This script does.

It puts one small mistake into a copy of the chip, runs the tests, and looks if one of them
complains. Then it takes the next mistake. A mistake that nobody notices shows a hole in
the tests (or a change that makes no difference, somebody has to look at it).

    python sabotage.py --count 100 --seed 1
    python sabotage.py --count 50 --start 48     go on with mistake number 48
    python sabotage.py --only 17                 repeat one mistake and show it

The mistakes are chosen by chance from all places in all Verilog files.
"""

import argparse
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# The fastest tests that find the most come first.
STEPS = [
    ("lockstep", "test_lockstep", {}),
    ("faults and host", "test_host,test_faults", {}),
    ("protocols", "test_uart,test_spi,test_i2c,test_together,test_more_protocols", {}),
    ("lockstep, longer", "test_lockstep", {"TEST_SCALE": "5", "TEST_SEED": "2"}),
]

# (name, pattern, replacement)
RULES = [
    ("== becomes !=", r"(?<![=!<>])==(?!=)", "!="),
    ("!= becomes ==", r"!=(?!=)", "=="),
    ("& becomes |", r"(?<=[\w\])]) & (?=[\w~!({|])", " | "),
    ("| becomes &", r"(?<=[\w\])}]) \| (?=[\w~!({])", " & "),
    ("~ is lost", r"~(?=[\w({])", ""),
    ("^ becomes |", r" \^ ", " | "),
    ("+ becomes -", r" \+ ", " - "),
    ("- becomes +", r" - ", " + "),
    ("<< becomes >>", r"<<", ">>"),
    (">> becomes <<", r">>", "<<"),
    ("0 becomes 1", r"1'b0", "1'b1"),
    ("1 becomes 0", r"1'b1", "1'b0"),
]


def places():
    """All possible mistakes: (file, position, old text, new text, meaning)."""
    found = []
    for name in sorted(os.listdir(os.path.join(ROOT, "src"))):
        if not name.endswith(".v"):
            continue
        text = open(os.path.join(ROOT, "src", name)).read()
        # Comments become spaces, so the positions stay the same.
        code = re.sub(r"/\*.*?\*/|//[^\n]*", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
        skip = [m.span() for m in re.finditer(r"localparam[^;]*;|wire _unused[^;]*;|parameter[^,)]*", code)]

        def ok(at):
            return not any(a <= at < b for a, b in skip)

        for meaning, pattern, new in RULES:
            for m in re.finditer(pattern, code):
                if ok(m.start()):
                    found.append((name, m.start(), m.group(), new, meaning))
        # A number is too big by one.
        for m in re.finditer(r"(\d+)'d(\d+)", code):
            bits, value = int(m.group(1)), int(m.group(2))
            if ok(m.start()) and bits < 32:
                found.append((name, m.start(), m.group(), "%d'd%d" % (bits, (value + 1) % (1 << bits)),
                              "a number is wrong by one"))
        # A register never gets its new value.
        for m in re.finditer(r"[\w\[\]:+* ]+ <= [^;]*;", code):
            if ok(m.start()) and "\n" not in m.group().strip():
                found.append((name, m.start(), m.group(), " ;", "an assignment is missing"))
        # A condition is turned around.
        for m in re.finditer(r"\bif \(", code):
            if ok(m.start()):
                depth, end = 0, m.end() - 1
                while True:
                    depth += {"(": 1, ")": -1}.get(code[end], 0)
                    end += 1
                    if depth == 0:
                        break
                old = code[m.start():end]
                if "rst" not in old:                       # a turned reset is too easy to notice
                    found.append((name, m.start(), old, "if (!" + old[3:] + ")", "a condition is turned around"))
    return found


def line_of(name, at):
    text = open(os.path.join(ROOT, "src", name)).read()
    return text.count("\n", 0, at) + 1, text.splitlines()[text.count("\n", 0, at)].strip()


def judge(mistake):
    """Run the tests on the broken chip. Returns the name of the step that noticed it."""
    name, at, old, new, _ = mistake
    with tempfile.TemporaryDirectory() as tmp:
        for folder in ("src", "sw", "programs", "test"):
            shutil.copytree(os.path.join(ROOT, folder), os.path.join(tmp, folder),
                            ignore=shutil.ignore_patterns("sim_build", "__pycache__", "*.fst", "output", "gate_level*"))
        path = os.path.join(tmp, "src", name)
        text = open(path).read()
        assert text[at:at + len(old)] == old
        open(path, "w").write(text[:at] + new + text[at + len(old):])
        test = os.path.join(tmp, "test")
        for step, modules, extra in STEPS:
            env = dict(os.environ, PWD=test, COCOTB_TEST_MODULES=modules, FST="", **extra)
            env.setdefault("TEST_SEED", "1")
            results = os.path.join(test, "results.xml")
            if os.path.exists(results):
                os.remove(results)
            try:
                run = subprocess.run(["make"], cwd=test, env=env, text=True, timeout=900,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            except subprocess.TimeoutExpired:
                return step + " (the simulation hangs)"
            if not os.path.exists(results):
                if re.search(r"syntax error|error:.*|rror\(s\) during elaboration", run.stdout):
                    return "not a legal chip"
                return step + " (the simulation stops)"
            if re.search(r"<(failure|error)", open(results).read()):
                return step
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--count", type=int, default=20, help="how many mistakes")
    p.add_argument("--seed", type=int, default=1, help="the choice of the mistakes")
    p.add_argument("--start", type=int, default=1, help="the number of the first mistake")
    p.add_argument("--only", type=int, help="only this mistake")
    args = p.parse_args()

    every = places()
    chosen = random.Random(args.seed).sample(every, len(every))
    print("%d possible mistakes" % len(every), flush=True)
    if args.only is not None:
        args.start, args.count = args.only, 1
    counts, tried, number = {}, 0, args.start - 1
    while tried < args.count and number < len(chosen):
        mistake = chosen[number]
        number += 1
        begin = time.time()
        step = judge(mistake)
        if step == "not a legal chip":
            continue
        tried += 1
        name, at, old, new, meaning = mistake
        line, text = line_of(name, at)
        print("%3d  %-14s line %-4d %-28s %-26s %4.0f s" % (
            number, name, line, meaning, "noticed: " + step if step else "NOBODY NOTICED", time.time() - begin), flush=True)
        if step is None or args.only is not None:
            print("     %s   ->   %s\n     in: %s" % (old.strip(), new.strip(), text), flush=True)
        key = (step or "nobody").split(" (")[0]
        counts[key] = counts.get(key, 0) + 1
    print("\n%d mistakes tried" % tried)
    for key in sorted(counts, key=counts.get, reverse=True):
        print("%5d  %s" % (counts[key], key))
    sys.exit(1 if counts.get("nobody") else 0)


if __name__ == "__main__":
    main()
