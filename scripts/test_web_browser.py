"""`make test-web`, run as a generated project runs it, with a stand-in for `wasm-pack`,
and the step of `web-engines.yml` that runs it, with a stand-in for `make`.

The test runner takes the browser from the environment and not from what wasm-pack
was asked for, so a driver of another browser left there would have the tests run
in that browser, and pass.

The step runs the tests again when none of them had begun, and only then: a rule
too wide passes a test that fails now and then, and one too narrow is not seen
before the day a browser stands still.
"""

import os
import pathlib
import subprocess
import tempfile
import textwrap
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


# What the test runner printed in CI, shortened: the first three are from Safari there,
# the refused session and the driver that did not start from Chrome.
OPENED = """\
    Finished `test` profile [unoptimized + debuginfo] target(s) in 0.56s
     Running unittests src/lib.rs (target/wasm32-unknown-unknown/debug/deps/crate.wasm)
Set timeout to 600 seconds...
Running headless tests in Safari on `http://127.0.0.1:49201/`
Try find `webdriver.json` for configure browser's capabilities:
Not found
"""
BEGAN = OPENED + "Loading Wasm module...\n\nrunning 54 tests\ntest utils::web_tests::one ... ok\n"
GAVE_UP = "Failed to detect test as having been run. It might have timed out.\n"
STOOD_STILL = (
    OPENED + "Loading Wasm module...\n" + GAVE_UP + "console output:\n"
    "    using deprecated parameters for the initialization function; pass a single object instead\n"
    "driver status: signal: 9 (SIGKILL)\nError: some tests failed\n",
    2,
)
PASSED = BEGAN + "\ntest result: ok. 54 passed; 0 failed; 0 ignored; 0 filtered out; finished in 62.40s\n", 0
FAILED = BEGAN + "\ntest result: FAILED. 53 passed; 1 failed; 0 ignored; 0 filtered out\n", 2
DID_NOT_END = BEGAN + GAVE_UP + "Error: some tests failed\n", 2
NO_SESSION = OPENED + "Error: failed to create a Safari session: session not created\n", 2
NO_DRIVER = OPENED[: OPENED.index("Running headless")] + "Error: driver failed to bind port during startup\n", 2
NOT_BUILT = "error[E0425]: cannot find value `x` in this scope\nerror: could not compile `crate`\n", 2

# Prints what the next run is to print, and says which limit it was given.
MAKE = """#!/bin/sh
cd "$RUNS"
n=$(($(cat count) + 1))
echo $n > count
echo "$* $WASM_BINDGEN_TEST_TIMEOUT" >> started
cat "$n.out"
exit "$(cat "$n.code")"
"""


def run_step(*runs, browser="safari", stall="false"):
    """The step's result, and what it started, when `make` prints and returns these."""
    text = (ROOT / "template/.github/workflows/{% if enable_web %}web-engines.yml{% endif %}.jinja").read_text()
    step = text[text.index("- name: Run the tests") :]
    script = textwrap.dedent(step[step.index("run: |\n") + 7 : step.index("        env:")])
    assert "{{" not in script and "{%" not in script, "an answer this test does not know"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "count").write_text("0")
        (tmp / "started").write_text("")
        for n, (output, code) in enumerate(runs, 1):
            (tmp / f"{n}.out").write_text(output)
            (tmp / f"{n}.code").write_text(str(code))
        (tmp / "make").write_text(MAKE)
        (tmp / "make").chmod(0o755)
        env = {"PATH": f"{tmp}:{os.environ['PATH']}", "RUNS": str(tmp), "RUNNER_TEMP": str(tmp)}
        env.update(WEB_BROWSER=browser, STALL=stall)
        done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
        return done, (tmp / "started").read_text().splitlines()


class Tries(unittest.TestCase):
    def expect(self, code, tries, *runs, **settings):
        done, started = run_step(*runs, **settings)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertEqual(started, ["test-web 300"] * tries)
        self.assertEqual(done.stderr, "")
        return [line for line in done.stdout.splitlines() if line.startswith("::")]

    def warning(self, n):
        return f"::warning::safari, try {n} of 3: no test had begun when it ended"

    def test_a_green_run_is_not_repeated(self):
        self.assertEqual(self.expect(0, 1, PASSED), [])

    def test_a_page_that_stood_still_is_opened_again(self):
        self.assertEqual(self.expect(0, 2, STOOD_STILL, PASSED), [self.warning(1)])
        self.assertEqual(self.expect(0, 3, STOOD_STILL, NO_SESSION, PASSED), [self.warning(1), self.warning(2)])

    def test_three_tries_are_all(self):
        self.assertEqual(self.expect(2, 3, *[STOOD_STILL] * 3), [self.warning(n) for n in (1, 2, 3)])

    def test_any_other_failure_is_not_repeated(self):
        others = {"failed": FAILED, "did not end": DID_NOT_END, "not built": NOT_BUILT, "no driver": NO_DRIVER}
        for name, run in others.items():
            with self.subTest(name):
                self.assertEqual(self.expect(2, 1, run, PASSED), [])
                self.assertEqual(self.expect(2, 2, STOOD_STILL, run, PASSED), [self.warning(1)])

    def test_another_browser_is_an_error(self):
        said = ["::error::the tests did not run in firefox"]
        self.assertEqual(self.expect(1, 1, PASSED, PASSED, browser="firefox"), said)

    def test_the_first_try_can_be_given_no_time(self):
        done, started = run_step(STOOD_STILL, PASSED, stall="true")
        self.assertEqual((done.returncode, started), (0, ["test-web 0", "test-web 300"]))


if __name__ == "__main__":
    unittest.main()
