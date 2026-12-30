"""
Tests for the patchers. Standard library only:

    python -m unittest discover tests

Most tests need no Godox files: they run on synthetic images that hold just the original
bytes at each patch site. The full SHA-256 check of every tier runs for each OEM image found
in models/<Model>/, _local_godox_assets/<Model>/ or the repository root, and is skipped
(visibly) for the others. Run it with the images present before trusting a change.
"""
import contextlib
import dataclasses
import hashlib
import importlib.util
import io
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_executable  # noqa: E402
import fwversion  # noqa: E402
import patcher_core as core  # noqa: E402
import patcher_gui  # noqa: E402
import patchlib  # noqa: E402

# What each tier may touch, as {part: [(file offset, length)]}. Written down here on purpose, from
# the byte-diff tables in the model READMEs, and not derived from patch.py, which it checks.
SITES = {
    ("AD600ProII", (1, 8)): {
        "version": [(0xF738, 8), (0x123FC, 8)], "fan": [(0xB4BC, 2)],
        "drain": [(0x76CC, 2), (0x76D0, 2)], "secondary drain": [(0x7744, 2), (0x7748, 2)],
        "hss": [(0x2D8F0, 28 * 2)], "throttle": [(0x761C, 2)]},
    ("AD600ProII", (1, 13)): {
        "version": [(0x10760, 8), (0x1374C, 8)], "fan": [(0xBB5C, 2)],
        "drain": [(0x7CB8, 2), (0x7CBC, 2)], "secondary drain": [(0x7D30, 2), (0x7D34, 2)],
        "hss": [(0x2F110, 28 * 2)], "throttle": [(0x7C08, 2)]},
    ("AD200ProII", (1, 5)): {
        "version": [(0x2EDCC, 20), (0x2EE14, 20), (0x2C4F8, 12)], "fan": [(0x178BA, 2), (0x1791A, 2)],
        "drain": [(0x63CA, 2), (0x63CE, 2), (0x63D4, 2), (0x63D8, 2)],
        "hss": [(0x354FE, 25 * 2), (0x35530, 25 * 2)]},
    ("AD100ProII", (1, 7)): {
        "version": [(0x239FC, 8), (0x24484, 8)], "fan": [(0x83A2, 2)],
        "drain": [(0x5224, 2), (0x5228, 2), (0x5278, 2), (0x527C, 2)],
        "hss": [(0x26F48, 11 * 25 * 2)]},
    ("V100N", (1, 4)): {
        "version": [(0x416E8, 20), (0x4172C, 24), (0x3CD34, 12)],
        "drain": [(0x7498, 2), (0x749C, 2), (0x74AE, 2), (0x74B2, 2)],
        "hss": [(0x49930, 11 * 22 * 2)]},
    ("V100N", (1, 5)): {
        "version": [(0x416E8, 20), (0x4172C, 24), (0x3CD34, 12)],
        "drain": [(0x7498, 2), (0x749C, 2), (0x74AE, 2), (0x74B2, 2)],
        "hss": [(0x49930, 11 * 22 * 2)]},
    ("iT30ProN", (1, 2)): {
        "version": [(0x3E1C4, 20), (0x3E214, 24)],
        "drain": [(0x81CC, 2), (0x81D0, 2), (0x81E2, 2), (0x81E6, 2)],
        "hss": [(0x43FAC, 11 * 22 * 2)]},
}
TIER_PARTS = {
    "S": ("version", "fan"),
    "R": ("version", "fan", "drain"),
    "X": ("version", "fan", "drain", "hss"),
    "R+": ("version", "fan", "drain", "secondary drain"),
    "X+": ("version", "fan", "drain", "secondary drain", "hss", "throttle"),
}
FOOTER = {"iT30ProN": range(0xA8000, 0xA8010)}  # MD5, recomputed by every tier

PATCHERS = {m.model_id: core._load_model_patcher(m.model_id) for m in core.MODEL_SPECS}


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def expected_bytes(model, tier_key):
    """Every byte offset the tier may edit, without the footer."""
    parts = SITES[model.model_id, model.godox_version]
    return {i for part in TIER_PARTS[tier_key] for offset, length in parts.get(part, ())
            for i in range(offset, offset + length)}


def label(model):
    return f"{model.model_id} {model.base_version_display}"


def synthetic_base(model):
    """An all-zero image of the right size with the original bytes at every patch site."""
    patcher = PATCHERS[model.model_id]
    data = bytearray(model.expected_size)
    for offset, old, _what in patchlib.patch_sites(patcher, model.godox_version, model.expected_size):
        data[offset:offset + len(old)] = old
    if hasattr(patcher, "FOOTER_OFF"):
        struct.pack_into("<H", data, patcher.FOOTER_OFF + 0x22, 0x12)
        data[-8:] = patcher.FOOTER_MAGIC
        data[patcher.FOOTER_OFF:patcher.FOOTER_OFF + 16] = hashlib.md5(data[:patcher.FOOTER_OFF]).digest()
    return bytes(data)


class Registry(unittest.TestCase):
    """The same facts are kept in several places on purpose; they must agree."""

    def test_patchers_match_model_specs(self):
        for model in core.MODEL_SPECS:
            with self.subTest(label(model)):
                patcher = PATCHERS[model.model_id]
                base = patcher.BASES[model.godox_version]
                self.assertEqual((base.filename, base.size, base.sha256),
                                 (model.oem_filename, model.expected_size, model.expected_sha256))
                self.assertEqual(tuple(t.tier_key for t in model.tiers), patcher.TIERS)

    def test_every_base_is_registered(self):
        registered = {(m.model_id, m.godox_version) for m in core.MODEL_SPECS}
        self.assertEqual(len(registered), len(core.MODEL_SPECS), "duplicate entry in MODEL_SPECS")
        for model_id, patcher in PATCHERS.items():
            for version in patcher.BASES:
                self.assertIn((model_id, version), registered)

    def test_versions_and_filenames(self):
        for model in core.MODEL_SPECS:
            patcher = PATCHERS[model.model_id]
            for tier in model.tiers:
                with self.subTest(f"{label(model)} {tier.tier_key}"):
                    code, name, _slug = fwversion.TIERS[tier.tier_key]
                    version = fwversion.build_version(*model.godox_version, tier.tier_key)
                    self.assertEqual((tier.tier_code, tier.name, tier.version_str), (code, name, version))
                    self.assertEqual(tier.display_version.lstrip("vV"), version)
                    self.assertEqual(tier.output_filename, fwversion.output_name(
                        patcher.OUT_PREFIX, patcher.V_PREFIX, *model.godox_version, tier.tier_key))

    def test_hashes_are_unique_and_well_formed(self):
        hashes = [m.expected_sha256 for m in core.MODEL_SPECS]
        hashes += [t.expected_sha256 for m in core.MODEL_SPECS for t in m.tiers]
        self.assertEqual(len(hashes), len(set(hashes)))
        for value in hashes:
            self.assertRegex(value, r"\A[0-9a-f]{64}\Z")

    def test_docs_list_every_hash(self):
        """Each file name shares a table row with its hash."""
        def check(doc, text, filename, sha256):
            row = re.search(rf"{re.escape(filename)}`.*{sha256}", text)
            self.assertTrue(row, f"{doc} has no row with {filename} and {sha256}")

        main_readme = read("README.md")
        for model in core.MODEL_SPECS:
            doc = f"models/{model.model_id}/README.md"
            readme = read(doc)
            with self.subTest(label(model)):
                check("README.md", main_readme, model.oem_filename, model.expected_sha256)
                check(doc, readme, model.oem_filename, model.expected_sha256)
                for tier in model.tiers:
                    check(doc, readme, tier.output_filename, tier.expected_sha256)

    def test_app_bundles_every_model(self):
        self.assertEqual(set(build_executable.MODEL_DIRS), {m.model_id for m in core.MODEL_SPECS})

    def test_only_tier_s_has_no_risk_text(self):
        for model in core.MODEL_SPECS:
            for tier in model.tiers:
                with self.subTest(f"{label(model)} {tier.tier_key}"):
                    self.assertEqual(bool(tier.risk), tier.tier_key != "S")


class PatchSites(unittest.TestCase):
    """What build_image() touches, checked without any Godox file."""

    def for_each_tier(self, check):
        for model in core.MODEL_SPECS:
            base = synthetic_base(model)
            for tier in model.tiers:
                with self.subTest(f"{label(model)} {tier.tier_key}"):
                    check(model, PATCHERS[model.model_id], base, tier.tier_key)

    def test_sites_are_listed_for_every_base(self):
        self.assertEqual(set(SITES), {(m.model_id, m.godox_version) for m in core.MODEL_SPECS})

    def test_each_tier_edits_exactly_its_own_sites(self):
        def check(model, patcher, base, tier):
            expected = expected_bytes(model, tier)
            declared = {i for offset, old, _ in patchlib.patch_sites(
                patcher, model.godox_version, model.expected_size, [tier])
                for i in range(offset, offset + len(old))}
            self.assertEqual(declared, expected)

            image = patcher.build_image(base, model.godox_version, tier)
            self.assertEqual(len(image), len(base))
            changed = {i for i, (a, b) in enumerate(zip(base, image)) if a != b}
            self.assertLessEqual(changed, expected | set(FOOTER.get(model.model_id, ())))
            parts = SITES[model.model_id, model.godox_version]
            for part in TIER_PARTS[tier]:
                for offset, length in parts.get(part, ()):
                    self.assertTrue(changed & set(range(offset, offset + length)), f"{part} 0x{offset:X} unchanged")

        self.for_each_tier(check)

    def test_every_wrong_original_byte_is_refused(self):
        def check(model, patcher, base, tier):
            no_footer_check = mock.patch.object(patcher, "check_footer", lambda _data: None) \
                if hasattr(patcher, "check_footer") else contextlib.nullcontext()
            data = bytearray(base)
            with no_footer_check:  # it would refuse any change by itself
                for i in sorted(expected_bytes(model, tier)):
                    data[i] ^= 0x01
                    try:
                        patcher.build_image(data, model.godox_version, tier)
                    except ValueError:
                        pass
                    else:
                        self.fail(f"wrong byte at 0x{i:X} not noticed")
                    data[i] ^= 0x01

        self.for_each_tier(check)

    def test_footer_is_checked_and_recomputed(self):
        model = core.MODEL_BY_ID["iT30ProN"]
        patcher, base = PATCHERS["iT30ProN"], synthetic_base(model)
        image = patcher.build_image(base, model.godox_version, "R")
        self.assertEqual(image[0xA8000:0xA8010], hashlib.md5(image[:0xA8000]).digest())
        broken = bytearray(base)
        broken[0x100] ^= 0x01  # outside every patch site
        with self.assertRaisesRegex(ValueError, "Footer MD5"):
            patcher.build_image(broken, model.godox_version, "R")

    def test_base_image_is_not_modified(self):
        def check(model, patcher, base, tier):
            data = bytearray(base)
            patcher.build_image(data, model.godox_version, tier)
            self.assertEqual(bytes(data), base)

        self.for_each_tier(check)

    def test_drain_doubles_and_tables_only_go_down(self):
        for model in core.MODEL_SPECS:
            patcher = PATCHERS[model.model_id]
            base = synthetic_base(model)
            drains, tables = [], []

            def drain(_data, _cmp, _sub, _reg, old, new, what):
                drains.append((what, old, new))

            def table(_data, _offset, old, new, what):
                tables.append((what, old, new))

            with mock.patch.object(patcher, "patch_drain", drain), \
                    mock.patch.object(patcher, "patch_halfwords", table):
                for tier in model.tiers:
                    patcher.build_image(base, model.godox_version, tier.tier_key)
            with self.subTest(label(model)):
                self.assertTrue(drains and tables)
                for what, old, new in drains:
                    self.assertEqual(new, 2 * old, what)
                    self.assertLessEqual(new, 255, what)  # an 8-bit immediate
                for what, old, new in tables:
                    self.assertEqual(len(old), len(new), what)
                    self.assertTrue(all(0.70 * a <= b < a for a, b in zip(old, new)), what)


class Listings(unittest.TestCase):
    """A listing with instruction bytes and data is a full copy of Godox's firmware (tools/disasm.py --full)."""

    def test_committed_listings_are_code_only(self):
        full = re.compile(r"^    [0-9a-f]{8}  (?:\.(?:word|byte|asciz) |[0-9a-f]{4}(?:[0-9a-f]{4})? )", re.M)
        folder = os.path.join(ROOT, "models")
        listings = [os.path.join(path, name) for path, _, names in os.walk(folder)
                    for name in names if name.endswith(".asm")]
        self.assertTrue(listings)
        for path in listings:
            with self.subTest(os.path.relpath(path, ROOT)):
                match = full.search(read(path))
                self.assertIsNone(match, match and match[0])


    @unittest.skipUnless(importlib.util.find_spec("capstone"), "capstone not installed")
    def test_complete_listings_are_refused_under_models(self):
        import disasm
        with tempfile.TemporaryDirectory() as tmp:
            image = os.path.join(tmp, "x.bin")
            with open(image, "wb") as f:
                f.write(bytes(64))
            out = os.path.join(ROOT, "models", "V100N", "disasm")
            with self.assertRaisesRegex(SystemExit, "refusing"):
                disasm.process(image, 0x08008000, out, "x", full=True)
            self.assertFalse(os.path.exists(os.path.join(out, "x.asm")))


class VersionStrings(unittest.TestCase):
    def test_replace_cstring(self):
        data = bytearray(b"v1.08\0\0\0next")
        fwversion.replace_cstring(data, 0, "v1.08", "1.08.02")
        self.assertEqual(bytes(data), b"1.08.02\0next")

    def test_replace_cstring_refuses(self):
        good = b"v1.08\0\0\0next"
        for why, data, offset, old, new in (
            ("no room for the NUL", good, 0, "v1.08", "v1.08.02"),
            ("different original", good, 0, "v1.07", "1.07.02"),
            ("printf format", good, 0, "v1.08", "%d"),
            ("padding in use", b"v1.08\0\1\0", 0, "v1.08", "1.08.02"),
            ("not word-aligned", b"\0" + good, 1, "v1.08", "1.08.02"),
        ):
            with self.subTest(why), self.assertRaises(ValueError):
                fwversion.replace_cstring(bytearray(data), offset, old, new)


class Building(unittest.TestCase):
    """patcher_core.build_selected_tiers() on a synthetic model."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = os.path.join(tmp.name, "out")
        real = core.MODEL_SPECS[0]
        base = synthetic_base(real)
        self.source = os.path.join(tmp.name, real.oem_filename)
        with open(self.source, "wb") as f:
            f.write(base)
        patcher = PATCHERS[real.model_id]
        tiers = tuple(dataclasses.replace(t, expected_sha256=patchlib.sha256(
            patcher.build_image(base, real.godox_version, t.tier_key))) for t in real.tiers)
        self.model = dataclasses.replace(real, expected_sha256=patchlib.sha256(base), tiers=tiers)
        self.keys = [t.tier_key for t in tiers]

    def test_writes_verified_files(self):
        built = core.build_selected_tiers(self.source, self.model, self.keys, self.out)
        self.assertEqual(sorted(os.listdir(self.out)), sorted(t.output_filename for t in self.model.tiers))
        for b in built:
            with open(b.output_path, "rb") as f:
                self.assertEqual(patchlib.sha256(f.read()), b.tier.expected_sha256)

    def test_wrong_output_hash_writes_nothing(self):
        bad = dataclasses.replace(self.model.tiers[-1], expected_sha256="0" * 64)
        model = dataclasses.replace(self.model, tiers=self.model.tiers[:-1] + (bad,))
        with self.assertRaisesRegex(RuntimeError, "build was written"):
            core.build_selected_tiers(self.source, model, self.keys, self.out)
        self.assertFalse(os.path.exists(self.out))

    def test_wrong_base_is_refused(self):
        with open(self.source, "r+b") as f:
            f.write(b"\xff")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            core.build_selected_tiers(self.source, self.model, ["S"], self.out)
        self.assertFalse(os.path.exists(self.out))

    def test_unknown_tier_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Tier Q is not available"):
            core.build_selected_tiers(self.source, self.model, ["S", "Q"], self.out)
        self.assertFalse(os.path.exists(self.out))

    def test_official_image_is_never_overwritten(self):
        named_like_an_output = os.path.join(os.path.dirname(self.source), self.model.tiers[0].output_filename)
        os.rename(self.source, named_like_an_output)
        with self.assertRaisesRegex(ValueError, "would be overwritten"):
            core.build_selected_tiers(named_like_an_output, self.model, self.keys)
        self.assertEqual(os.listdir(os.path.dirname(self.source)), [os.path.basename(named_like_an_output)])
        with open(named_like_an_output, "rb") as f:
            self.assertEqual(patchlib.sha256(f.read()), self.model.expected_sha256)

    def test_images_are_found_whatever_their_case(self):
        base = patchlib.Base("V100N_V9.99.bin", 1, "")
        folder = os.path.join(os.path.dirname(self.source), "models", "V100N")
        os.makedirs(folder)
        path = os.path.join(folder, "v100n_v9.99.BIN")
        with open(path, "wb"):
            pass
        with mock.patch.object(patchlib, "REPO_ROOT", os.path.dirname(self.source)):
            self.assertEqual(patchlib.find_base_files("V100N", {(9, 99): base}), [path])

    def test_failed_write_leaves_no_file(self):
        folder = os.path.dirname(self.source)
        with mock.patch.object(patchlib.os, "replace", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            patchlib.write_atomic(os.path.join(folder, "image.bin"), b"data")
        self.assertEqual(os.listdir(folder), [os.path.basename(self.source)])


class CommandLine(unittest.TestCase):
    def test_problems_are_one_line_and_exit_1(self):
        for path in ("no such file.bin", os.path.join(ROOT, "README.md")):
            with self.subTest(path):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    status = patcher_gui.run_cli(path, "R", None)
                self.assertEqual(status, 1)
                self.assertRegex(err.getvalue(), r"\AError: .+\n\Z")

    def test_cli_works_without_tkinter(self):
        code = ("import sys; sys.modules['tkinter'] = None; sys.path.insert(0, 'tools'); "
                "import patcher_gui; sys.exit(patcher_gui.run_cli('missing.bin', 'R', None))")
        res = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((res.returncode, res.stderr), (1, "Error: File not found: missing.bin\n"))


class OfficialImages(unittest.TestCase):
    """Full check against the real images, where they are present."""

    def test_every_tier_hash(self):
        for model in core.MODEL_SPECS:
            with self.subTest(label(model)):
                patcher = PATCHERS[model.model_id]
                found = patchlib.find_base_files(
                    model.model_id, {model.godox_version: patcher.BASES[model.godox_version]})
                if not found:
                    self.skipTest(f"{model.oem_filename} not present")
                with tempfile.TemporaryDirectory() as out:
                    built = core.build_selected_tiers(
                        found[0], model, [t.tier_key for t in model.tiers], out)
                    self.assertEqual(len(built), len(model.tiers))
                    written = {}
                    for name in os.listdir(out):
                        with open(os.path.join(out, name), "rb") as f:
                            written[name] = hashlib.sha256(f.read()).hexdigest()
                    self.assertEqual(written, {t.output_filename: t.expected_sha256 for t in model.tiers})


if __name__ == "__main__":
    unittest.main()
