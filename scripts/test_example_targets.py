"""The example app's Apple targets: the step of `copier.yml` that raises them, run as
copier runs it, and the part of the Makefile that hands them to Xcode.

The renders in CI skip the steps, so nothing else sees this one before somebody
generates a project.
"""

import os
import pathlib
import platform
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


def exported(ios, macos):
    """What a recipe that builds the example app gets from the Makefile, under this machine's make."""
    text = (ROOT / "template/Makefile.jinja").read_text()
    part = text[text.index("# Xcode 27 builds nothing below") : text.index("# Run example/integration_test/ on a device.")]
    assert "{{" not in part and "{%" not in part, "an answer this test does not know"
    recipe = '%:\n\t@echo "$$FLUTTER_XCODE_IPHONEOS_DEPLOYMENT_TARGET $$FLUTTER_XCODE_MACOSX_DEPLOYMENT_TARGET"\n'
    with tempfile.TemporaryDirectory() as tmp:
        for system, name, version in (("ios", "IPHONEOS", ios), ("macos", "MACOSX", macos)):
            file = pathlib.Path(tmp, "example", system, "Runner.xcodeproj/project.pbxproj")
            file.parent.mkdir(parents=True)
            file.write_text(f"\t\t\t\t{name}_DEPLOYMENT_TARGET = {version};\n" * 3)
        pathlib.Path(tmp, "Makefile").write_text(f"EXAMPLE_DIR = example\n{part}\n{recipe}")
        # A shell leaves a short string last in the environment, and make 4.4 on
        # Linux crashed on it (4.30.0, every `make build-example`).
        env = {"PATH": os.environ["PATH"], "_": "make"}
        made = subprocess.run(["make", "build-example"], cwd=tmp, env=env, capture_output=True, text=True)
        assert made.returncode == 0, f"make exited with {made.returncode}: {made.stderr}"
        return made.stdout.split()


class ExportedToXcode(unittest.TestCase):
    def expect(self, given, wanted):
        self.assertEqual(exported(*given), wanted if platform.system() == "Darwin" else [])

    def test_an_older_app_gets_the_lowest_xcode_takes(self):
        self.expect(("13.0", "10.15"), ["15.0", "12.0"])

    def test_a_newer_app_keeps_its_own(self):
        self.expect(("16.0", "12.3"), ["16.0", "12.3"])


if __name__ == "__main__":
    unittest.main()
