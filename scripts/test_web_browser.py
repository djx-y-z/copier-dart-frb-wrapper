"""`make test-web`, run as a generated project runs it, with a stand-in for `wasm-pack`.

The test runner takes the browser from the environment and not from what wasm-pack
was asked for, so a driver of another browser left there would have the tests run
in that browser, and pass.
"""

import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Says what it was called with, where, and which drivers it was left.
WASM_PACK = """#!/bin/sh
echo "wasm-pack $*"
echo "in $(basename "$PWD")"
env | grep '^[A-Z]*DRIVER' || true
"""

ANOTHER_BROWSERS = {
    name + suffix: "/somewhere"
    for name in ("GECKODRIVER", "SAFARIDRIVER", "CHROMEDRIVER", "MSEDGEDRIVER")
    for suffix in ("", "_REMOTE")
}


def test_web(*arguments, **environment):
    """What `make test-web` with these arguments, in this environment, starts."""
    text = (ROOT / "template/Makefile.jinja").read_text()
    part = text[text.index("WEB_BROWSER ?= chrome") :]
    part = part[: part.index("{%- endif %}")]
    assert "{{" not in part and "{%" not in part, "an answer this test does not know"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "rust").mkdir()
        (tmp / "bin").mkdir()
        (tmp / "bin/wasm-pack").write_text(WASM_PACK)
        (tmp / "bin/wasm-pack").chmod(0o755)
        (tmp / "Makefile").write_text(part)
        env = {"PATH": f"{tmp}/bin:{os.environ['PATH']}", **environment}
        return subprocess.run(
            ["make", "-s", "test-web", *arguments], cwd=tmp, env=env, capture_output=True, text=True
        )


class Browser(unittest.TestCase):
    def expect(self, made, *arguments):
        self.assertEqual(made.returncode, 0, made.stderr)
        started = ["wasm-pack test --headless " + " ".join(arguments), "in rust"]
        self.assertEqual(made.stdout.splitlines(), started)

    def test_chrome_unless_told_otherwise(self):
        self.expect(test_web(), "--chrome --lib")

    def test_each_browser_gets_its_own_driver(self):
        self.expect(test_web("CHROMEDRIVER=/a driver"), "--chrome --chromedriver /a driver --lib")
        self.expect(
            test_web("WEB_BROWSER=firefox", "GECKODRIVER=/a driver", "CHROMEDRIVER=/another"),
            "--firefox --geckodriver /a driver --lib",
        )
        self.expect(test_web("WEB_BROWSER=safari", "CHROMEDRIVER=/another"), "--safari --lib")

    def test_a_driver_in_the_environment_does_not_choose_the_browser(self):
        for browser, driver in (
            ("chrome", "--chromedriver /somewhere "),
            ("firefox", "--geckodriver /somewhere "),
            ("safari", ""),
        ):
            with self.subTest(browser):
                made = test_web("WEB_BROWSER=" + browser, **ANOTHER_BROWSERS)
                self.expect(made, f"--{browser} {driver}--lib")

    def test_the_other_arguments_come_last(self):
        self.expect(test_web("ARGS=--release -- --nocapture"), "--chrome --lib --release -- --nocapture")

    def test_a_browser_it_does_not_know_starts_nothing(self):
        for browser in ("", "edge", "chrome firefox"):
            with self.subTest(browser):
                made = test_web("WEB_BROWSER=" + browser)
                self.assertNotEqual(made.returncode, 0)
                self.assertEqual(made.stdout, f"WEB_BROWSER is chrome, firefox or safari, not '{browser}'\n")


if __name__ == "__main__":
    unittest.main()
