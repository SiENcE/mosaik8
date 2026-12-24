#!/usr/bin/env python3
"""`[build] fast_code`: SDCC optimises harder, and never at the cost of a ROM.

The contract this pins:
  - the knob: absent = off, a bool only, an APPLIED key;
  - OFF, `lcc` gets exactly the arguments it always got (byte-identical);
  - ON, both flags reach the compile, TOGETHER: without --opt-code-speed, SDCC
    4.5.1 emits `adc hl, de` for the SM83 at a high allocation level;
  - when the optimised build fails (it does not compile, or it crosses a ROM
    bank), the build repeats WITHOUT the flags and SAYS so - no silent
    downgrade, and no failed build because of an optimiser;
  - an optimised program with banked DATA is held to the bank window too,
    although it has no banked code.
"""
import contextlib
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import mosaik8_build as mb                              # noqa: E402
from mosaik8_targets import FAST_CODE_FLAGS             # noqa: E402

FAILS = []


def check(label, cond, note=""):
    print("[%s] %s%s" % ("PASS" if cond else "FAIL", label,
                         ("  -- %s" % note) if note else ""))
    if not cond:
        FAILS.append(label)


def cfg(value):
    c = mb.BuildConfig.__new__(mb.BuildConfig)
    c.config = {"build": {} if value is None else {"fast_code": value}}
    return c


class FakeGbdk:
    """Stands in for lcc: records each run; `bad` says which ones fail."""
    version_info = {"type": "fake"}

    def __init__(self, bad=lambda flags: False, map_end=0x3000):
        self.runs, self.bad, self.map_end = [], bad, map_end

    def compile_assembly(self, files, rom, platform, debug=False,
                         extra_flags=None):
        flags = list(extra_flags or [])
        self.runs.append(flags)
        print("Compiling with fake: lcc")
        if self.bad(flags):
            print("STDERR: game.asm:2489: Error: <a> Invalid Addressing Mode")
            return False
        with open(rom, "wb") as f:
            f.write(b"rom")
        if "-Wl-m" in flags:
            end = self.map_end if FAST_CODE_FLAGS[0] in flags else 0x3000
            with open(os.path.splitext(rom)[0] + ".map", "w") as f:
                f.write("_CODE   00000200    %08X =   1. bytes (REL,CON)\n"
                        % (end - 0x200))
        return True


class FakeGen:
    def __init__(self, bank_units=None, data_bank_syms=None):
        self.bank_units = bank_units or {}
        self.data_bank_syms = data_bank_syms or {}
        self._func_banks = ()
        self.native_huge_imported = False


def link(value, gbdk, gen=None, platform="gameboy"):
    """The builder's real link step over a fake lcc: (ok, printed text)."""
    b = mb.MosaikBuilder.__new__(mb.MosaikBuilder)
    b.config, b.gbdk = cfg(value), gbdk
    b.compiler = type("C", (), {"code_generator": gen or FakeGen()})()
    b._gbdk_cart_flags = lambda *a, **k: ["-Wm-yt0x19"]
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as tmp:
        with contextlib.redirect_stdout(out):
            ok = b.link_rom(["a.c"], os.path.join(tmp, "g.gb"), platform, False)
    return ok, out.getvalue()


def main():
    check("absent -> off", cfg(None).get_fast_code() is False)
    check("true reads true", cfg(True).get_fast_code() is True)
    for bad in (1, "yes"):
        try:
            cfg(bad).get_fast_code()
            check("%r refused" % (bad,), False)
        except ValueError:
            check("%r refused" % (bad,), True)
    check("an APPLIED build key (config honesty)",
          "fast_code" in mb.BuildConfig.APPLIED_KEYS["build"])
    check("the two flags go together",
          "-Wf--opt-code-speed" in FAST_CODE_FLAGS
          and any("--max-allocs-per-node" in f for f in FAST_CODE_FLAGS))

    g = FakeGbdk()
    ok, text = link(None, g)
    check("off: one run with the arguments it always had",
          ok and g.runs == [["-Wm-yt0x19"]], repr(g.runs))

    g = FakeGbdk()
    ok, text = link(True, g)
    check("on: one run, both flags", ok and len(g.runs) == 1
          and g.runs[0] == ["-Wm-yt0x19"] + FAST_CODE_FLAGS, repr(g.runs))
    check("on: nothing warned", "NOT in this ROM" not in text)

    g = FakeGbdk(bad=lambda f: FAST_CODE_FLAGS[0] in f)
    ok, text = link(True, g)
    check("it does not compile: built again without the flags",
          ok and g.runs[1:] == [["-Wm-yt0x19"]], repr(g.runs))
    check("... and SAID, with the compiler's reason",
          "fast_code is NOT in this ROM" in text
          and "Invalid Addressing Mode" in text, text[:200])

    g = FakeGbdk(bad=lambda f: True)
    ok, text = link(True, g)
    check("a program that is really broken still fails",
          ok is False and len(g.runs) == 2)

    for name, gen in (("banked code", FakeGen(bank_units={1: "x"})),
                      ("banked data only", FakeGen(data_bank_syms={1: ["t"]}))):
        g = FakeGbdk(map_end=0x4100)
        ok, text = link(True, g, gen)
        check("%s: optimised code past the bank window falls back" % name,
              ok and len(g.runs) == 2 and "NOT in this ROM" in text
              and FAST_CODE_FLAGS[0] not in g.runs[1], repr(g.runs))

    if FAILS:
        print("\n%d FAILED" % len(FAILS))
        return 1
    print("\nAll fast_code checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
