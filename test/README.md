# The tests

You need Python, Icarus Verilog 12 or newer, and:

```
pip install -r requirements.txt
```

| Command | What it does |
|---|---|
| `make` | all tests, always with the same random numbers |
| `make COCOTB_TEST_MODULES=test_i2c` | one group |
| `make COCOTB_TEST_MODULES=test_i2c COCOTB_TEST_FILTER=dead` | one test |
| `make TEST_SEED=1234` | other random numbers |
| `make TEST_SEED=random` | new random numbers every time |
| `make TEST_SCALE=10` | ten times as many random rounds |
| `make soak` | ten complete runs with new numbers, stops at the first problem |
| `make GATES=yes` | the netlist instead of the Verilog, see below |

`make` ends without an error even if a test fails. Look at the table at the end, or run
`python -m cocotb_tools.check_results results.xml`.

**If a test fails**, its log shows the line `... uses TEST_SEED=1234`. Run it again with this
number and you get exactly the same failure. The waves are in `tb.fst`, open them with
[Surfer](https://surfer-project.org) or GTKWave.

## What is in this folder

| File | Content |
|---|---|
| `tb.v` | the board: wires with pull-up resistors around the chip |
| `harness.py` | the host, a wave recorder, the random numbers |
| `bus_models.py`, `more_models.py` | the devices on the other side, written from the protocol rules |
| `test_host.py` | the host port: memory, registers, broken transfers, full queues |
| `test_uart.py`, `test_spi.py`, `test_i2c.py` | the three main protocols, in both roles |
| `test_faults.py` | every kind of mistake: is it exactly the ordered one? |
| `test_together.py` | three protocols at the same time, only one of them gets a fault |
| `test_more_protocols.py` | JTAG, PS/2, WS2812, 1-Wire, CAN |
| `test_lockstep.py` | random programs, compared clock by clock with the Python model |
| `test_campaign.py` | three I2C drivers against seven bad days, writes `output/campaign.md` |
| `test_demo_board.py` | the self-test for the real board, run on the simulated chip |

## Tests on the real gates

GitHub does this by itself after each layout. To do it by hand, put the netlist from the layout
here and set the folder of the PDK:

```
cp ../runs/wokwi/final/nl/tt_um_sami1337_murphy.nl.v gate_level_netlist.v
PDK_ROOT=/path/to/pdk make GATES=yes
```

This needs Icarus Verilog 13. Version 12 shows only X for the gate models of this process.
