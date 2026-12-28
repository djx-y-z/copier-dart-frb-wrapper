"""Runs one step of a workflow as bash gets it, with a stand-in for `gh`.

The stand-in answers as GitHub does, out of what a test gives it, and applies
the scripts' own `--jq` filters with `jq`, which GitHub's runners have. What it
was asked to change it only writes down.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / "template/.github/workflows"

FAKE_GH = """#!/usr/bin/env python3
import json, os, pathlib, shutil, subprocess, sys
here, args = pathlib.Path(os.environ["FAKE_GH"]), sys.argv[1:]
def option(name):
    return args[args.index(name) + 1] if name in args else None
def answer(body):
    if option("--jq"):
        done = subprocess.run(["jq", "-r", option("--jq")], input=json.dumps(body), text=True)
        sys.exit(done.returncode)
    print(body if isinstance(body, str) else json.dumps(body))
    sys.exit()
def fields(pr):
    return {name: pr[name] for name in option("--json").split(",")}
answers = json.loads((here / "answers.json").read_text())
if args[:2] == ["run", "download"]:
    source = here / "artifact"
    if not source.exists():
        sys.exit("no valid artifacts found to download")
    assert option("--name") == "update-evidence", args
    shutil.copytree(source, option("--dir"))
    with (here / "downloads").open("a") as f:
        f.write(args[2] + "\\n")
    sys.exit()
if args[:2] == ["pr", "list"]:
    head, base = option("--head"), option("--base")
    answer([fields(p) for p in answers["prs"]
            if head in (None, p["headRefName"]) and base in (None, p["baseRefName"])])
if args[:2] == ["pr", "close"]:
    with (here / "closed").open("a") as f:
        f.write(json.dumps([int(args[2]), option("--comment")]) + "\\n")
    sys.exit()
if args[:2] == ["pr", "edit"]:
    (here / "edited").write_text(json.dumps(args[3:]))
    sys.exit()
if args[:2] == ["pr", "view"]:
    pr = answers.get("pr") or {str(p["number"]): p for p in answers.get("prs", [])}.get(args[2])
    if pr is None:
        sys.exit("gh: HTTP 502")
    answer(fields(pr))
assert args[0] == "api", args
if answers["api"].get(args[1]) is None:
    print("gh: Not Found (HTTP 404): " + args[1], file=sys.stderr)
    sys.exit(1)
answer(answers["api"][args[1]])
"""


def script(name, workflow, **answers):
    """The `run:` block of the step called [name], with [answers] rendered in."""
    text = workflow.read_text(encoding="utf-8")
    parts = text.split(f"      - name: {name}\n")
    assert len(parts) == 2, f"one step is called {name!r}, found {len(parts) - 1}"
    lines = []
    for line in parts[1].split("        run: |\n", 1)[1].splitlines():
        if line.strip() and not line.startswith(" " * 10):
            break
        lines.append(line[10:])
    body = "\n".join(lines) + "\n"
    for key, value in answers.items():
        body = body.replace("{{ %s }}" % key, value)
    if workflow.suffix == ".jinja":
        assert "{{" not in body and "{%" not in body, "rendered text the test would not see"
    return body


@unittest.skipIf(
    shutil.which("jq") is None and not os.environ.get("CI"), "needs jq, as gh has one"
)
class StepCase(unittest.TestCase):
    """A test of the steps of [workflow], in a checkout and a runner of its own."""

    workflow = None
    answers = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.here = pathlib.Path(tmp.name)
        for name in ("bin", "temp", "tree"):
            (self.here / name).mkdir()
        gh = self.here / "bin/gh"
        gh.write_text(FAKE_GH.replace("/usr/bin/env python3", sys.executable))
        gh.chmod(0o755)
        self.temp, self.tree = self.here / "temp", self.here / "tree"
        self.output, self.summary = self.here / "output", self.here / "summary"

    def run_step(self, name, github=None, **env):
        """Runs one step against [github], what the stand-in answers from.

        Returns the exit code, the log and the step's outputs.
        """
        (self.here / "answers.json").write_text(json.dumps(github or {"pr": None, "api": {}}))
        self.output.write_text("")
        self.summary.write_text("")
        done = subprocess.run(
            ["bash", "-e", "-c", script(name, self.workflow, **self.answers)],
            capture_output=True,
            text=True,
            cwd=self.tree,
            env={
                "PATH": f"{self.here / 'bin'}:{os.environ['PATH']}",
                "FAKE_GH": str(self.here),
                "RUNNER_TEMP": str(self.temp),
                "GITHUB_OUTPUT": str(self.output),
                "GITHUB_STEP_SUMMARY": str(self.summary),
                "GH_REPO": "owner/project",
                "PR": "5",
                **env,
            },
        )
        written = [line.split("=", 1) for line in self.output.read_text().splitlines()]
        return done.returncode, done.stdout + done.stderr, dict(written)
