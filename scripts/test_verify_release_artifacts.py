"""The glibc floor of `verify_release_artifacts.py`, on ELF files made here.

The script is rendered per project, so it is rendered here too, by hand: the
one answer it takes, and the lines a project with Web support gets.
"""

import contextlib
import io
import pathlib
import re
import struct
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "template/scripts/verify_release_artifacts.py.jinja"


def rendered(floor):
    """The script's names, as a project whose `linux_min_glibc` is `floor` has them."""
    text = re.sub(r"\n\{%- .*? %\}", "", SCRIPT.read_text())
    text = text.replace("{{ linux_min_glibc }}", floor)
    assert "{{" not in text and "{%" not in text, "an answer this test does not know"
    names = {"__name__": "rendered"}
    exec(compile(text, str(SCRIPT), "exec"), names)
    return names


def elf(*strings, needed="libc.so.6"):
    """A little-endian x86_64 ELF with one dynamic segment, which names `strings`."""
    table = b"\0" + b"".join(s.encode() + b"\0" for s in (needed, *strings))
    dynamic_at = 64 + 56
    table_at = dynamic_at + 4 * 16
    header = bytearray(64)
    header[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", header, 18, 0x3E)
    struct.pack_into("<Q", header, 0x20, 64)
    struct.pack_into("<HH", header, 0x36, 56, 1)
    segment = struct.pack("<IIQQQQQQ", 2, 4, dynamic_at, dynamic_at, 0, 64, 64, 8)
    dynamic = b"".join(
        struct.pack("<QQ", *entry) for entry in ((1, 1), (5, table_at), (10, len(table)), (0, 0))
    )
    return bytes(header) + segment + dynamic + table


class GlibcFloor(unittest.TestCase):
    def check(self, floor, data, slug="linux-x86_64"):
        """What the check complains of, and what it prints."""
        names = rendered(floor)
        report, printed = [], io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(printed):
            path = pathlib.Path(tmp) / "libproject.so"
            path.write_bytes(data)
            names["check"](slug, path, names["EXPECTED"][slug], report)
        return report, printed.getvalue()

    def test_a_newer_glibc_than_the_readme_names_is_refused(self):
        report, printed = self.check("2.34", elf("GLIBC_2.2.5", "GLIBC_2.38", "GLIBC_2.17"))
        self.assertEqual(len(report), 1, report)
        self.assertIn("needs glibc 2.38", report[0])
        self.assertIn("2.34 is enough", report[0])
        self.assertIn("needs=2.38", printed)

    def test_the_one_it_names_and_an_older_one_pass(self):
        for floor in ("2.38", "2.40"):
            report, _ = self.check(floor, elf("GLIBC_2.38", "GLIBC_2.9"))
            self.assertEqual(report, [])

    def test_versions_compare_as_numbers(self):
        # As text, 2.9 would be newer than 2.38.
        report, printed = self.check("2.38", elf("GLIBC_2.9"))
        self.assertEqual(report, [])
        self.assertIn("needs=2.9", printed)

    def test_without_a_named_one_it_only_prints(self):
        report, printed = self.check("", elf("GLIBC_2.41"))
        self.assertEqual(report, [])
        self.assertIn("needs=2.41", printed)

    def test_other_names_in_the_table_are_not_versions(self):
        report, printed = self.check("2.34", elf("GLIBC_PRIVATE", "my_GLIBC_2.99", "GLIBC_2.99_x"))
        self.assertEqual(report, [])
        self.assertNotIn("needs=", printed)

    def test_neither_is_text_outside_the_table(self):
        report, printed = self.check("2.34", elf("GLIBC_2.17") + b"\0GLIBC_2.99\0")
        self.assertEqual(report, [])
        self.assertIn("needs=2.17", printed)

    def test_android_has_no_glibc_to_name(self):
        report, printed = self.check("2.34", elf("LIBC", needed="libc.so"), slug="android-x86_64")
        self.assertEqual(report, [])
        self.assertNotIn("needs=", printed)


if __name__ == "__main__":
    unittest.main()
