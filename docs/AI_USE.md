# Who did what: the AI and the human

The rules of the contest allow AI and ask for an honest description. Here it is.

**In one sentence:** the idea and the requirements came from Sami Maitah, and the AI Claude
wrote almost everything that you see in this repository.

## The part of the human

* The choice of the contest and of the idea: a protocol engine that makes mistakes on purpose,
  so that engineers can test if a device survives.
* The three kinds of mistakes that had to be there: flip a bit, drop an ACK, stretch the clock.
* The requirements: UART, SPI and I2C only by changing the program, 8x4 tiles, the Tiny Tapeout
  template, Verilog, an assembler in Python, one program for each protocol, tests with random
  inputs, a document that explains every module.
* The order of the work: first the smallest complete version, then improvements.
* A stop rule: if the tests do not pass by a fixed day, the project ends.

### What Sami checked himself

> **To be written by Sami before the entry is sent.** Only he can write this part. Please say
> what you did and what you did not do. Ideas for checks that show real understanding:
>
> * run all tests and the proofs on your own computer,
> * change one line of Verilog and see which test fails,
> * write one new program, for example the servo in chapter 10 of `EXPLAIN.md`,
> * explain chapter 2 of `EXPLAIN.md` to another person without reading it.

## The part of the AI

Claude (model Claude Opus 5.6 by Anthropic, used in the Claude app with its own Linux
workspace) did this work in December 2026:

| Part | Written by |
|---|---|
| Architecture: lanes, bit clock, traps, fault labels, the four actions and four modes | Claude |
| All Verilog in `src/` | Claude |
| Assembler, host library, Python model, simulator | Claude |
| All example programs | Claude |
| All tests, device models and proofs | Claude |
| The settings for the layout, and trial layouts to find them | Claude |
| All documents, also this one | Claude |
| Top level interface, GitHub workflows, first version of the Makefile, test bench and `config.json` | the Tiny Tapeout template, changed by Claude |

The fault labels, the glitch, the random mode, the watchdog, the checksum unit and the
protocols beyond UART, SPI and I2C were not in the request. Claude added them, because the
contest asks for flexibility and for something unique.

## How we know that the AI did not just say "it works"

An AI can write wrong code in a very convincing voice. So nothing here is based on its word.
Everything can be run again by anybody:

* the tests check the chip against models of the other side and against a second description of
  the chip,
* the proofs are checked by a tool that does not know who wrote the design,
* the tests and the proofs were tested too, with mistakes that were planted on purpose,
* the layout and its checks run on GitHub, with the official Tiny Tapeout flow.

**The AI did make mistakes.** Five bugs and one timing problem in the chip, and four bugs in the
example programs, are listed in [VERIFICATION.md](VERIFICATION.md), together with the way each of
them was found. Some of the tests were wrong too, and one of them was almost useless in its first
version: it ran, it was green, and it reached only a small part of the cases. The count of reached
cases showed it.

The last bug (a lost word in the host port) is worth a thought. Every test was green, and the
Python model agreed with the chip in every clock, because the same author had put the same wrong
idea into both. It was found only by reading the design again and doubting one sentence.

A weak point stays: the chip, the tests and the device models have the same author. If Claude
misunderstood a rule of a protocol, all three can be wrong in the same way. Only a test with
real devices can remove this doubt.

## What comes from other people

* The project template, its workflows and its layout flow: Tiny Tapeout (Apache 2.0).
* The idea of two shift registers, two queues and a second pin action in the same instruction is
  known from the PIO of the RP2040. No code was taken from it.
* The random generator is "xorshift" by George Marsaglia, with the 16 bit shifts 7, 9, 8.
* The public repository `ihp-um-janestreet-prism` was opened to see how full a chip of this
  process can be and still be wired. No code was taken from it.
* Inspiration that fault injection is useful in daily work: the I2C fault injector of Linux.
