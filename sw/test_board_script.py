# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Runs demo_board.main() without a board.

The two lowest layers are replaced: a fake "ttboard" library, and behind it the Python
model of the chip. So the complete script is tested, with its pin wiggling and its order
of steps. Run with:  python -m pytest sw
"""

import sys
import types

import demo_board
import murphy_model


class FakeBoard:
    """Every access to a pin takes CLOCKS chip clocks, like slow MicroPython code."""
    CLOCKS = 6

    def __init__(self):
        self.chip = None
        self.ui = 0
        self.calls = []

    # ---- what ttboard.util.platform offers ----
    def write_ui_in_byte(self, value):
        self.ui = value
        self._wait()

    def read_uo_out_byte(self):
        return self.chip.uo_out() if self.chip else 0

    # ---- what the DemoBoard object offers ----
    def enable(self):
        self.calls.append("enable")

    def clock_project_PWM(self, hz):
        assert 0 < hz <= 50_000_000
        self.calls.append("clock")

    def reset_project(self, on):
        self.calls.append("reset on" if on else "reset off")
        self.chip = None if on else murphy_model.Chip(4)
        self._wait()

    def _wait(self):
        if self.chip:
            for _ in range(self.CLOCKS):
                self.chip.clock(self.ui, 0xFF)


def run_main(monkeypatch, capsys, board):
    tt = types.SimpleNamespace(
        mode=None, clock_project_PWM=board.clock_project_PWM, reset_project=board.reset_project,
        shuttle=types.SimpleNamespace(
            tt_um_sami1337_murphy=types.SimpleNamespace(enable=board.enable)))
    modules = {
        "ttboard": types.ModuleType("ttboard"),
        "ttboard.demoboard": types.SimpleNamespace(DemoBoard=types.SimpleNamespace(get=lambda: tt)),
        "ttboard.mode": types.SimpleNamespace(RPMode=types.SimpleNamespace(ASIC_RP_CONTROL=1)),
        "ttboard.util": types.ModuleType("ttboard.util"),
        "ttboard.util.platform": types.SimpleNamespace(
            write_ui_in_byte=board.write_ui_in_byte, read_uo_out_byte=board.read_uo_out_byte),
    }
    modules["ttboard.util"].platform = modules["ttboard.util.platform"]
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    demo_board.main()
    return capsys.readouterr().out


def test_the_script_finds_a_good_chip(monkeypatch, capsys):
    board = FakeBoard()
    text = run_main(monkeypatch, capsys, board)
    assert board.calls == ["enable", "clock", "reset on", "reset off"]
    assert "PROBLEM" not in text and text.endswith("0 problems\n")


def test_the_script_notices_a_dead_chip(monkeypatch, capsys):
    """All outputs stay 0, as if no chip was there. The script must say so and not hang."""
    class Dead(FakeBoard):
        def read_uo_out_byte(self):
            return 0
    monkeypatch.setattr(demo_board, "wait_for", lambda chip, lane, count: [0] * count)
    text = run_main(monkeypatch, capsys, Dead())
    assert text.startswith("PROBLEM") and not text.endswith("\n0 problems\n")
