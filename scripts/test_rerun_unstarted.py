"""The script of `rerun-unstarted.yml`, run as bash gets it, with a stand-in for `gh`.

Nothing in a generated project runs that workflow before the day it is needed,
and a wrong decision there shows as a run nobody re-ran, or as jobs run again
that had failed for a reason. The stand-in answers as GitHub does, by page, by
attempt and by the filters asked for, and applies the script's own `--jq`
filters with `jq`, which GitHub's runners have.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "template/.github/workflows/rerun-unstarted.yml.jinja"

FAKE_GH = """#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys, urllib.parse
here, args = pathlib.Path(os.environ["FAKE_GH"]), sys.argv[1:]
if args[:2] == ["run", "rerun"]:
    with (here / "restarts").open("a") as f:
        f.write(json.dumps(args) + "\\n")
    if (here / "refusal").exists():
        sys.exit((here / "refusal").read_text())
    sys.exit()
assert args[0] == "api", args
path, _, query = next(a for a in args if a.startswith("repos/")).partition("?")
asked = dict(urllib.parse.parse_qsl(query))
asked.update(args[i + 1].split("=", 1) for i, a in enumerate(args) if a == "-f")
answers = json.loads((here / "answers.json").read_text())
if path not in answers:
    sys.exit("gh: Not Found (HTTP 404): " + path)
key, items = answers[path]
left = here / "failures.json"
failures = json.loads(left.read_text())
if failures.get(path):
    failures[path] -= 1
    left.write_text(json.dumps(failures))
    print("half an ans")
    sys.exit("gh: HTTP 502")
if key == "workflow_runs":
    items = [r for r in items if asked.get("event", r["event"]) == r["event"]
             and asked.get("branch", r["head_branch"]) == r["head_branch"]]
size = int(asked.get("per_page", 30))
if key == "jobs" and size > 20:
    # 53 jobs on one page took GitHub 8 to 11 seconds, and it stops at ten.
    sys.exit("gh: HTTP 502")
pages = [items[i:i + size] for i in range(0, len(items), size)] or [[]] if key else [items]
for page in pages if "--paginate" in args else pages[:1]:
    body = json.dumps({key: page} if key else page)
    done = subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=body, text=True)
    if done.returncode:
        sys.exit(done.returncode)
"""

NO_RUNNER = "The job was not acquired by Runner of type hosted even after multiple attempts"
RUN = "repos/owner/project/actions/runs/100"
RUNS = "repos/owner/project/actions/workflows/7/runs"
JOBS = f"{RUN}/attempts/2/jobs"


def run(number, run_id, repo="owner/project", title="A title", event="push", branch="main"):
    return {
        "id": run_id,
        "run_number": number,
        "display_title": title,
        "head_repository": {"full_name": repo},
        "event": event,
        "head_branch": branch,
    }


def job(job_id, name, conclusion="cancelled", steps=0):
    return {"id": job_id, "name": name, "conclusion": conclusion, "steps": [{}] * steps}


class Workflow(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()

    def test_every_watched_name_is_a_workflow_here(self):
        # `workflow_run` finds a workflow by its name and says nothing of one
        # that does not exist, so a renamed workflow would just stop being watched.
        block = re.search(r"\n    workflows:\n(.*?)\n    types:", self.text, re.S)
        watched = re.findall(r"^      - (.+)$", block[1], re.M)
        names = {
            line[len("name: ") :]
            for path in WORKFLOW.parent.iterdir()
            for line in path.read_text().splitlines()
            if line.startswith("name: ")
        }
        self.assertEqual(len(watched), 4, watched)
        self.assertEqual([name for name in watched if name not in names], [])

    def test_it_acts_on_failed_runs_alone_and_stops_after_five_restarts(self):
        condition = re.search(r"\n    if: >-\n(.*?)\n    runs-on:", self.text, re.S)[1]
        self.assertEqual(
            condition.split(),
            "github.event.workflow_run.conclusion == 'failure' && "
            "github.event.workflow_run.run_attempt < 6".split(),
        )
        self.assertIn("five times at most (`run_attempt < 6`)", self.text)

    def test_it_may_restart_and_read_annotations_and_nothing_else(self):
        block = re.search(r"\npermissions:\n((?:  .+\n)+)", self.text)[1]
        self.assertEqual(block.split("\n"), ["  actions: write", "  checks: read", ""])


@unittest.skipIf(
    shutil.which("jq") is None and not os.environ.get("CI"), "needs jq, as gh has one"
)
class RerunUnstarted(unittest.TestCase):
    def decide(
        self, runs, jobs, annotations=None, event="push", refusal=None, attempt=2, failures=None
    ):
        """Runs the script for attempt 2 of run 100, number 50.

        Returns its exit code, its output and the restarts it asked for.
        """
        text = WORKFLOW.read_text()
        marker = "        run: |\n"
        self.assertEqual(text.count(marker), 1, "one step, one script")
        script = textwrap.dedent(text.split(marker)[1])
        for tag in ("{{", "{%"):
            self.assertNotIn(tag, script, "rendered text this test would not see")
        # A null key: GitHub answers with the thing itself, not with a list under a name.
        answers = {
            RUN: [None, {"run_attempt": attempt}],
            RUNS: ["workflow_runs", runs],
            JOBS: ["jobs", jobs],
        }
        for each in jobs:
            message = (annotations or {}).get(each["id"], NO_RUNNER)
            path = f"repos/owner/project/check-runs/{each['id']}/annotations"
            answers[path] = [None, [{"message": message}]]
        with tempfile.TemporaryDirectory() as tmp:
            here = pathlib.Path(tmp)
            (here / "bin").mkdir()
            gh, pause = here / "bin/gh", here / "bin/sleep"
            gh.write_text(FAKE_GH.replace("/usr/bin/env python3", sys.executable))
            pause.write_text("#!/bin/sh\n")
            gh.chmod(0o755)
            pause.chmod(0o755)
            (here / "answers.json").write_text(json.dumps(answers))
            (here / "failures.json").write_text(json.dumps(failures or {}))
            if refusal:
                (here / "refusal").write_text(refusal)
            done = subprocess.run(
                ["bash", "-c", script],
                capture_output=True,
                text=True,
                env={
                    "PATH": f"{here / 'bin'}:{os.environ['PATH']}",
                    "FAKE_GH": tmp,
                    "REPO": "owner/project",
                    "RUN_ID": "100",
                    "RUN_NUMBER": "50",
                    "ATTEMPT": "2",
                    "WORKFLOW_ID": "7",
                    "BRANCH": "main",
                    "EVENT": event,
                    "HEAD_REPO": "owner/project",
                    "TITLE": "A title",
                },
            )
            asked = here / "restarts"
            lines = asked.read_text().splitlines() if asked.exists() else []
            restarts = [json.loads(line) for line in lines]
            return done.returncode, done.stdout + done.stderr, restarts

    def assertRestarted(self, decision):
        code, output, restarts = decision
        self.assertEqual(code, 0, output)
        # --failed, or every job would run again, a finished upload included.
        self.assertEqual(
            restarts, [["run", "rerun", "100", "--failed", "--repo", "owner/project"]], output
        )

    def assertLeft(self, decision, why):
        code, output, restarts = decision
        self.assertEqual((code, restarts), (0, []), output)
        self.assertIn(why, output)

    def test_restarts_a_run_whose_jobs_never_got_a_runner(self):
        decision = self.decide(
            [run(50, 100)],
            [job(1, "build", "success", 9), job(2, "macOS"), job(3, "docs", "skipped")],
        )
        self.assertRestarted(decision)
        self.assertIn('Job "macOS" never got a runner.', decision[1])
        self.assertIn("the 1 job(s) of attempt 2", decision[1])

    def test_an_older_run_listed_first_does_not_replace_it(self):
        # As GitHub answered on 2026-12-15: a run a week older came first, and
        # the choice of the first one left main red.
        self.assertRestarted(self.decide([run(24, 90), run(50, 100)], [job(1, "macOS")]))

    def test_a_newer_run_replaces_it_wherever_it_is_listed(self):
        for runs in ([run(51, 101), run(50, 100)], [run(50, 100), run(51, 101)]):
            self.assertLeft(self.decide(runs, [job(1, "macOS")]), "Run 101 has replaced run 100")

    def test_a_branch_of_the_same_name_in_a_fork_does_not(self):
        runs = [run(51, 101, repo="someone/project"), run(50, 100)]
        self.assertRestarted(self.decide(runs, [job(1, "macOS")]))

    def test_neither_does_another_branch_or_a_run_started_by_hand(self):
        runs = [run(52, 102, branch="next"), run(51, 101, event="workflow_dispatch"), run(50, 100)]
        self.assertRestarted(self.decide(runs, [job(1, "macOS")]))

    def test_after_another_workflow_only_the_same_title_does(self):
        jobs, event = [job(1, "macOS")], "workflow_run"
        # The two are not on one branch either: such a run is recorded on the
        # default one, whatever it tests.
        other = [run(51, 101, title="Another release", event=event), run(50, 100, event=event)]
        self.assertRestarted(self.decide(other, jobs, event=event))
        same = [run(51, 101, event=event, branch="other"), run(50, 100, event=event)]
        self.assertLeft(self.decide(same, jobs, event=event), "Run 101 has replaced run 100")

    def test_a_job_that_started_and_failed_leaves_the_run(self):
        jobs = [job(1, "macOS"), job(2, "tests", "failure", 4)]
        self.assertLeft(self.decide([run(50, 100)], jobs), 'Job "tests" started and failed')

    def test_so_does_one_on_the_last_page_of_a_long_list(self):
        jobs = [job(n, f"macOS {n}") for n in range(1, 53)] + [job(53, "tests", "failure", 4)]
        self.assertLeft(self.decide([run(50, 100)], jobs), 'Job "tests" started and failed')

    def test_a_job_cancelled_for_another_reason_leaves_the_run(self):
        decision = self.decide(
            [run(50, 100)], [job(1, "macOS")], {1: "The run was canceled by @someone."}
        )
        self.assertLeft(decision, "not for want of a runner")

    def test_a_run_that_is_at_a_later_attempt_is_left(self):
        # The workflow's own run, started again by hand: its attempt never got a
        # runner, and the newest may have failed for a reason.
        decision = self.decide([run(50, 100)], [job(1, "macOS")], attempt=3)
        self.assertLeft(decision, "Run 100 is at attempt 3 by now")

    def test_an_answer_github_breaks_off_is_asked_for_again(self):
        for path in (RUN, RUNS, JOBS, "repos/owner/project/check-runs/1/annotations"):
            with self.subTest(path):
                decision = self.decide([run(50, 100)], [job(1, "macOS")], failures={path: 2})
                self.assertRestarted(decision)

    def test_but_not_for_ever(self):
        code, output, restarts = self.decide(
            [run(50, 100)], [job(1, "macOS")], failures={JOBS: 3}
        )
        self.assertEqual((code, restarts), (1, []), output)

    def test_a_run_somebody_has_restarted_already_is_no_failure(self):
        refusal = "run 100 cannot be rerun; This workflow is already running"
        code, output, _ = self.decide([run(50, 100)], [job(1, "macOS")], refusal=refusal)
        self.assertEqual(code, 0, output)
        self.assertIn(refusal, output)

    def test_any_other_refusal_is(self):
        code, output, _ = self.decide(
            [run(50, 100)], [job(1, "macOS")], refusal="HTTP 403: Resource not accessible"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("HTTP 403", output)


if __name__ == "__main__":
    unittest.main()
