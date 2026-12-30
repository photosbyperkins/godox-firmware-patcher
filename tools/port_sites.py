#!/usr/bin/env python3
"""
Find a model's patch sites in a new Godox release.

    python tools/port_sites.py AD600ProII path/to/AD600PROII_v1.13.bin [--from 1.08]

Takes every site models/<Model>/patch.py writes to in a known version and looks for it in the
new image: code by the instructions around it (branch targets and literal-pool offsets are
ignored, since they move), tables and format strings by content. The site's own instruction is
not part of the match, so a changed constant shows up as a difference instead of "not found".
If nothing matches, a second pass also ignores structure offsets ([r4, #0xe]), which shift when
Godox adds a field; such a match says so.

The result is a lead, not proof. Read each routine in a complete listing of the new image
(disasm.py --file) before adding the offsets to patch.py.

Requires capstone >= 5 and the known OEM image (see README.md > Usage).
"""
import argparse
import os
import re
import sys

import disasm
import patcher_core as core
import patchlib

MAX_CONTEXT, MIN_CONTEXT = 12, 3        # instructions on each side of a site
MOVING = re.compile(r"\[pc, #-?(?:0x[0-9a-f]+|\d+)\]")
FIELD = re.compile(r"\[(\w+)(?:, #(?:0x[0-9a-f]+|\d+))?\]")


def signature(ins):
    """An instruction without the parts that change when code moves."""
    m = ins.mnemonic
    if m.startswith(("b", "cb", "adr")) and not m.startswith(("bic", "bf")) and "#" in ins.op_str:
        return m, re.sub(r"#0x[0-9a-f]+$|#\d+$", "#", ins.op_str)
    return m, MOVING.sub("[pc]", ins.op_str)


class Code:
    def __init__(self, data, base):
        self.data, self.base = data, base
        self.img = disasm.Image(data, base)
        self.img.run()
        self.addrs = sorted(self.img.insns)
        self.index = {a: i for i, a in enumerate(self.addrs)}
        self.sigs = [signature(self.img.insns[a]) for a in self.addrs]
        self.loose = [(m, FIELD.sub(r"[\1+]", ops)) for m, ops in self.sigs]

    def text(self, addr):
        ins = self.img.insns[addr]
        return f"{ins.mnemonic} {ins.op_str}"

    def function(self, addr):
        return max((f for f in self.img.funcs if f <= addr), default=None)


def find_code(old_sigs, new_sigs, i):
    """(context size, [indexes in new]) for the largest context that matches anywhere."""
    for size in range(MAX_CONTEXT, MIN_CONTEXT - 1, -1):
        before, after = old_sigs[max(i - size, 0):i], old_sigs[i + 1:i + 1 + size]
        n = len(before)
        hits = [k for k in range(n, len(new_sigs) - len(after))
                if new_sigs[k - 1] == before[-1]
                and new_sigs[k - n:k] == before and new_sigs[k + 1:k + 1 + len(after)] == after]
        if hits:
            return size, hits
    return 0, []


def find_bytes(data, needle):
    hits, at = [], data.find(needle)
    while at >= 0:
        hits.append(at)
        at = data.find(needle, at + 1)
    return hits


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model", choices=sorted(core.MODEL_BY_ID))
    ap.add_argument("new_image")
    ap.add_argument("--from", dest="version", help="known version to start from (default: the newest)")
    args = ap.parse_args()

    patcher = core._load_model_patcher(args.model)
    versions = {f"{major}.{minor:02d}": (major, minor) for major, minor in patcher.BASES}
    if args.version and args.version not in versions:
        ap.error(f"known versions: {', '.join(versions)}")
    version = versions[args.version] if args.version else max(patcher.BASES)
    known = patcher.BASES[version]
    found = patchlib.find_base_files(args.model, {version: known})
    if not found:
        sys.exit(f"{known.filename} not found (see README.md > Usage)")
    with open(found[0], "rb") as f:
        old_data = f.read()
    with open(args.new_image, "rb") as f:
        new_data = f.read()
    if patchlib.sha256(old_data) != known.sha256:
        sys.exit(f"{found[0]} is not the official {known.filename}")

    base = patcher.BASE_ADDR
    old, new = Code(old_data, base), Code(new_data, base)
    print(f"{known.filename} -> {os.path.basename(args.new_image)}  "
          f"({len(old_data):,} -> {len(new_data):,} bytes, load address 0x{base:08X})\n")

    unclear = 0
    for offset, original, what in patchlib.patch_sites(patcher, version, known.size):
        addr = base + offset
        if addr in old.index:
            i, how = old.index[addr], ""
            size, hits = find_code(old.sigs, new.sigs, i)
            if not hits:
                size, hits = find_code(old.loose, new.loose, i)
                how = ", structure offsets differ"
            hits = [new.addrs[k] for k in hits]
            print(f"{what}: 0x{addr:08X}  {old.text(addr)}")
            for hit in hits[:5]:
                same = new_data[hit - base:hit - base + len(original)] == original
                print(f"    0x{hit:08X} (file 0x{hit - base:X}) in fn_{new.function(hit):08x}  {new.text(hit)}"
                      f"{'' if same else '   <- DIFFERENT INSTRUCTION'}")
        else:
            hits = [base + h for h in find_bytes(new_data, original)]
            print(f"{what}: 0x{addr:08X}  {len(original)} bytes of data")
            for hit in hits[:5]:
                refs = ", ".join(f"0x{r:08X}" for r in sorted(new.img.dxref.get(hit, ())))
                print(f"    0x{hit:08X} (file 0x{hit - base:X}), same content{', used at ' + refs if refs else ''}")
        if len(hits) == 1:
            verdict = "unique"
        elif addr in hits and addr not in old.index:   # e.g. the identical rows of one table
            verdict = f"{len(hits)} identical copies, one at the old address"
        else:
            verdict = f"AMBIGUOUS, {len(hits)} matches" if hits else "NOT FOUND"
            unclear += 1
        note = f" (context: {size} instructions each side{how})" if hits and addr in old.index else ""
        print(f"    -> {verdict}{note}")

    # Text slots hold the old version number, so they never match: list the new number's copies.
    print("\nText that looks like a version number in the new image:")
    for m in re.finditer(rb"[ -~]*[vV]\d\.\d\d[ -~]*(?=\0)", new_data):
        at = base + m.start()
        refs = ", ".join(f"0x{r:08X}" for r in sorted(new.img.dxref.get(at, ())))
        print(f"    0x{at:08X} (file 0x{m.start():X}) {m[0].decode()!r}{', used at ' + refs if refs else ''}")
    print(f"\n{unclear} site(s) need a manual search." if unclear else "\nEvery site has one match, or a copy at its old address.")


if __name__ == "__main__":
    main()
