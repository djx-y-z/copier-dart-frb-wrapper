"""The step of `copier.yml` that raises the example app's Apple targets, run as copier runs it.

The renders in CI skip the steps, so nothing else sees this one before somebody
generates a project.
"""

import pathlib
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def raised(ios, macos, ios_library="13.0", macos_library="10.15"):
    """The targets the step leaves in projects that `flutter create` gave these."""
    text = (ROOT / "copier.yml").read_text()
    step = re.search(r'\n  - command:\n      - "\{\{ _copier_python \}\}"\n      - -c\n      - \|\n(.*?)\n\n', text, re.S)
    code = textwrap.dedent(step[1])
    code = code.replace("{{ ios_min_version }}", ios_library)
    code = code.replace("{{ macos_min_version }}", macos_library)
    assert "{{" not in code and "{%" not in code, "an answer this test does not know"
    with tempfile.TemporaryDirectory() as tmp:
        files = {}
        for system, name, version in (("ios", "IPHONEOS", ios), ("macos", "MACOSX", macos)):
            files[system] = pathlib.Path(tmp, "example", system, "Runner.xcodeproj/project.pbxproj")
            files[system].parent.mkdir(parents=True)
            line = f"\t\t\t\t{name}_DEPLOYMENT_TARGET = {version};\n"
            files[system].write_bytes(("// é\r\n" + line * 3 + "\t\t\t\tSDKROOT = x;\n").encode())
        subprocess.run([sys.executable, "-c", code], cwd=tmp, check=True)
        result = []
        for file in files.values():
            written = file.read_bytes().decode()
            assert written.startswith("// é\r\n") and written.endswith("\t\t\t\tSDKROOT = x;\n"), written
            found = re.findall(r"_DEPLOYMENT_TARGET = ([\d.]+);", written)
            assert len(found) == 3 and len(set(found)) == 1, found
            result.append(found[0])
        return tuple(result)


class ExampleTargets(unittest.TestCase):
    def test_what_the_pinned_flutter_writes_is_raised(self):
        self.assertEqual(raised("13.0", "10.15"), ("15.0", "12.0"))

    def test_what_a_newer_flutter_writes_stays(self):
        self.assertEqual(raised("16.0", "12.3"), ("16.0", "12.3"))

    def test_a_newer_library_takes_the_example_with_it(self):
        self.assertEqual(raised("13.0", "10.15", "16.4", "13.0"), ("16.4", "13.0"))

    def test_versions_are_compared_as_numbers(self):
        self.assertEqual(raised("9.0", "10.9", "15.10", "12.0"), ("15.10", "12.0"))


if __name__ == "__main__":
    unittest.main()
