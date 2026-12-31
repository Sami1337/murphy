#!/usr/bin/env python3
# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Who checks the proofs? This script does.

A proof can be worthless without telling you: if its rules forbid too much, nothing can
happen, and then everything is "true". So we put one mistake into a copy of the chip. The
tool must then find a real example: inputs that begin with a reset and break the statement
within 12 clocks. If it finds none, the statement is bad.

    make break
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")

# (proof, file, right text, wrong text, what the mistake means)
MISTAKES = [
    ("idle", "fault_slot.v", "armed & (site != 2'd0)", "(site != 2'd0)",
     "a slot works although nobody armed it"),
    ("idle", "fault_unit.v", "wire new_drop    = ev & (", "wire new_drop    = ev & (~|rnd[7:0] | ",
     "a DROP by chance, without an order"),
    ("idle", "fault_unit.v", "gl_left <= 8'd0;\n      gl_pin  <= 2'd0;", "gl_left <= 8'd1;\n      gl_pin  <= 2'd0;",
     "a glitch right after the reset"),
    ("stretch", "fault_unit.v", "(left[25:1] != 25'd0)", "(left != 26'd0)",
     "the freeze is one clock too long"),
    ("stretch", "fault_unit.v", "<< {len0[15:14], 2'b00}", "<< {len0[15:14], 1'b0}",
     "the scale of LEN is wrong"),
    ("stretch", "fault_unit.v", "endless & ~(we[0] | we[3])", "endless",
     "REAL BUG 1: a CTL write in the first clock of an endless freeze gets lost"),
    ("pins", "pads.v", "if (any_drv[b]) uio_out[b] <= ~any_low[b];", "uio_out[b] <= ~any_low[b];",
     "REAL BUG 2: an open drain pin pushes high for a moment when it is let go"),
    ("pins", "pads.v", "any_drv[b] & (uio_oe[b] | (uio_out[b] == ~any_low[b]))", "any_drv[b]",
     "value and enable change together"),
    ("pins", "pads.v", "any_low = any_low | lane_low[16*k +: 16]", "any_low = any_low ^ lane_low[16*k +: 16]",
     "two lanes that pull low cancel each other"),
    ("queue", "fifo.v", "if (do_pop) rp", "if (pop) rp",
     "a read from an empty queue moves the read pointer"),
    ("queue", "fifo.v", "assign full  = level[3]", "assign full  = (level == 4'd7)",
     "the last box is never used"),
    ("queue", "fifo.v", "push & ~full", "push",
     "a full queue takes one more word"),
    ("same", "engine.v", "(op == OP_OUT) ? out_bit : in_bit", "(op == OP_OUT) ? (out_bit ^ flip) : in_bit",
     "the checksum sees the wrong bit"),
    ("same", "engine.v", "last_bit <= out_bit;", "last_bit <= out_bit ^ flip;",
     "the program can see the wrong bit"),
    ("same", "engine.v", "pin_val[main_pin] <= out_bit ^ flip;", "pin_val[main_pin] <= out_bit;",
     "a FLIP does nothing"),
    ("same", "engine.v", "pin_val[main_pin] <= out_bit ^ flip;",
     "pin_val[main_pin] <= out_bit ^ flip; if (flip) pin_val[~main_pin] <= 1'b0;",
     "a FLIP touches a second pin"),
    ("same", "engine.v", "wire   exec      = ready & ~hold;", "wire   exec      = ready & ~hold & ~drop;",
     "a DROP makes the program wait"),
    ("frozen", "ticker.v", "end else if (!hold) begin", "end else begin",
     "the bit clock goes on during a STRETCH"),
    ("frozen", "engine.v", "wire   exec      = ready & ~hold;", "wire   exec      = ready;",
     "the instruction does not wait for the end of the STRETCH"),
    ("frozen", "engine.v", "pin_val  <= 4'hF;\n      pin_drv  <= 4'h0;\n    end else begin",
     "pin_val  <= 4'hF;\n    end else begin", "a stopped lane keeps driving its pins"),
    ("door", "host_port.v", "taken <= real_word;", "taken <= 1'b1;",
     "REAL BUG 3: a word that comes just after the chip showed 'empty' gets lost"),
    ("door", "host_port.v", "real_word <= full;", "real_word <= ~full;",
     "real words stay in the queue, and nothing is taken out"),
    ("door", "host_port.v", "out       <= rdata;", "out       <= {rdata[15:1], 1'b0};",
     "the host gets a wrong last bit"),
]

# A real example for these proofs needs more than 128 clocks: the host must first send 16
# address bits, and SCK is slow. That is too long for the search. So here we only look
# that the proof does not pass any more. (test_host.py has the real example.)
TOO_LONG = {"door"}


def main():
    bad = 0
    for proof, name, right, wrong, meaning in MISTAKES:
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(SRC, os.path.join(tmp, "src"))
            os.mkdir(os.path.join(tmp, "formal"))
            for f in os.listdir(HERE):
                if f.endswith((".v", ".sby")):
                    shutil.copy(os.path.join(HERE, f), os.path.join(tmp, "formal"))
            path = os.path.join(tmp, "src", name)
            text = open(path).read()
            if text.count(right) != 1:
                sys.exit("%s: the text to replace is there %d times: %s" % (name, text.count(right), right))
            open(path, "w").write(text.replace(right, wrong))
            path = os.path.join(tmp, "formal", "murphy.sby")
            if proof not in TOO_LONG:
                text = open(path).read()
                open(path, "w").write(text.replace("mode prove\ndepth 4", "mode bmc\ndepth 12"))
            run = subprocess.run(["yowasp-sby", "-f", "murphy.sby", proof], text=True,
                                 cwd=os.path.join(tmp, "formal"), stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT)
            done = re.search(r"DONE \((\w+)", run.stdout)
            answer = done.group(1) if done else "ERROR"
        ok = answer == "FAIL" or (proof in TOO_LONG and answer == "UNKNOWN")
        bad += not ok
        print("%-8s %-8s %s" % (proof, "noticed" if ok else "MISSED (%s)" % answer, meaning), flush=True)
    print("%d of %d mistakes noticed" % (len(MISTAKES) - bad, len(MISTAKES)))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
