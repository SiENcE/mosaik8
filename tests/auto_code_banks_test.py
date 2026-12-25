#!/usr/bin/env python3
"""`[build] code_banks = "auto"`: ROM banks only for a program that needs them.

The contract:
  - it is a value of the knob beside a list; anything else is refused;
  - a program that fits is built ONCE, without banks;
  - one that does not is built again with AUTO_CODE_BANKS, and if that is not
    enough with the bytecode in a bank too, and the build SAYS so;
  - a build that fails for another reason fails at once, with its own output;
  - no other project takes the new path, and the consoles outside
    AUTO_BANK_PLATFORMS build plainly;
  - with a compiler: a real program past 32 KB links.
"""
import contextlib
import io
import os
import shutil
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

import mosaik8_build as mb                                          # noqa: E402
from mosaik8_targets import (AUTO_BANK_PLATFORMS, AUTO_CODE_BANKS,  # noqa: E402
                             MISFIT_SIGNS)

FAILS = []


def check(label, cond, note=""):
    print("[%s] %s%s" % ("PASS" if cond else "FAIL", label,
                         ("  -- %s" % note) if note else ""))
    if not cond:
        FAILS.append(label)


def cfg(**build):
    c = mb.BuildConfig.__new__(mb.BuildConfig)
    c.config = {"build": build}
    return c


def attempt(outputs, platform="gameboy", **build):
    """Build over a fake compile + link that prints `outputs` one after the
    other ("" = it worked): (ok, what each pass had on, the text)."""
    b = mb.MosaikBuilder.__new__(mb.MosaikBuilder)
    b.config = cfg(**build)
    b.compiler = type("C", (), {"code_generator": type("G", (), {})()})()
    passes = []

    def compile_sources(*_a, **_k):
        passes.append((bool(b.config.get_code_banks()), b.config.get_bank_bytecode()))
        return ["a.c"]

    def link_rom(*_a, **_k):
        text = outputs[len(passes) - 1]
        print(text or "linked")
        return not text

    b.compile_sources, b.link_rom = compile_sources, link_rom
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
        ok = b.build_target([], platform, tmp, "g", False)
    left = (b.config._auto_banks, b.config._auto_bytecode)
    check("nothing stays switched on after the build", left == ((), False), repr(left))
    return ok, passes, out.getvalue()


def main():
    check("auto reads as no banks before a build needs them",
          cfg(code_banks="auto").get_code_banks() == [])
    for bad in ("on", True, [1]):
        try:
            cfg(code_banks=bad).get_code_banks()
            check("%r refused" % (bad,), False)
        except ValueError:
            check("%r refused" % (bad,), True)
    check("scripts is not in the list (the codegen refuses it)",
          "scripts" not in AUTO_CODE_BANKS)

    big, window, area = ("STDERR: error: ROM is too large for number of banks",
                         "Error: the resident image ends at 0x4242, past 0x4000",
                         "ld65: Error: ... memory area overflow")
    for text in (big, window, area):
        check("a misfit is known by %r" % text[:30], any(s in text for s in MISFIT_SIGNS))

    ok, passes, text = attempt([""], code_banks="auto")
    check("fits: one plain build", ok and passes == [(False, False)], repr(passes))
    check("... and nothing is said", "again" not in text)
    ok, passes, text = attempt([big, ""], code_banks="auto")
    check("too big: built again with banks",
          ok and passes == [(False, False), (True, False)], repr(passes))
    check("... and it says so, without the first link's error",
          'code_banks = "auto"' in text and big not in text)
    ok, passes, text = attempt([big, window, ""], code_banks="auto")
    check("still too big: the bytecode banks too",
          ok and passes[-1] == (True, True) and len(passes) == 3, repr(passes))
    ok, passes, text = attempt([big, window, window], code_banks="auto")
    check("never fits: fails with the last link's words",
          not ok and window in text and big not in text)
    ok, passes, text = attempt(["game.c:3: error 20: Undefined identifier"],
                               code_banks="auto")
    check("another failure ends the build and is shown",
          not ok and len(passes) == 1 and "error 20" in text)
    ok, passes, text = attempt([big], code_banks=["vm.music"])
    check("a list is one build, as ever", not ok and passes == [(True, False)])
    ok, passes, text = attempt([big])
    check("no key is one build, as ever", not ok and passes == [(False, False)])
    check("the Lynx, the NES and the Mega Duck are outside",
          not {"lynx", "nes", "megaduck"} & set(AUTO_BANK_PLATFORMS))
    ok, passes, text = attempt([area], platform="lynx", code_banks="auto")
    check("... and build plainly", not ok and passes == [(False, False)])

    real()
    print("\n%s" % ("All tests passed." if not FAILS else "FAILED: %s" % FAILS))
    return 1 if FAILS else 0


#: One function of code no optimiser folds, 96 times: past 32 KB together,
#: under 16 KB in each of the four modules.
_FUNC = "    function f%d(a: u16) -> u16 {\n%s        return a\n    }\n    export f%d\n"


def real():
    gbdk = os.path.join(ROOT, "gbdk", "bin")
    if not (os.path.isdir(gbdk) and any(n.startswith("lcc") for n in os.listdir(gbdk))):
        print("[SKIP] no GBDK: the real build")
        return
    body = "".join("        a = a * %d + (a >> %d)\n" % (3 + 2 * k, 1 + k % 7)
                   for k in range(14))
    tmp = tempfile.mkdtemp(prefix="autobank_")
    try:
        os.makedirs(os.path.join(tmp, "src"))
        with open(os.path.join(tmp, "mosaik.toml"), "w", encoding="utf-8") as f:
            f.write('[project]\nname = "big"\ntarget_platforms = ["gameboy"]\n'
                    '[source]\nfolder = "src/"\n[build]\ncode_banks = "auto"\n')
        names = ("rooms", "songs", "clips", "glue")
        for name in names:
            with open(os.path.join(tmp, "src", name + ".mos"), "w", encoding="utf-8") as f:
                f.write('module "%s" {\n%s}\n'
                        % (name, "".join(_FUNC % (i, body, i) for i in range(24))))
        calls = "".join("        v = %s.f%d(v)\n" % (n, i) for n in names for i in range(24))
        with open(os.path.join(tmp, "src", "main.mos"), "w", encoding="utf-8") as f:
            f.write('module "main" {\n%s    var v: u16\n    function main() {\n%s    }\n'
                    '    export main\n}\n'
                    % ("".join('    import "%s"\n' % n for n in names), calls))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ok = mb.MosaikBuilder().build(os.path.join(tmp, "mosaik.toml"), "gameboy")
        text = out.getvalue()
        rom = os.path.join(tmp, "build", "gameboy", "big.gb")
        size = os.path.getsize(rom) if os.path.isfile(rom) else 0
        check("a real program past 32 KB links with banks",
              bool(ok) and size > 32768 and "Building again" in text,
              "%s, %d bytes\n%s" % (ok, size, text[-1500:]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
