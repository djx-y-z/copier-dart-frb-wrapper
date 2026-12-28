"""The steps of `ai-review.yml` around the agent, run as bash gets them, with a stand-in for `gh`.

The agent cannot be run here. What surrounds it can: the steps that decide what
it is shown of an upstream update, and the ones that tell a reader what it
looked at. A mistake in the first is a review of claims nobody could check, and
in the second a "No findings" that reads as though somebody had.

The stand-in answers as GitHub does and applies the scripts' own `--jq` filters
with `jq`, which GitHub's runners have.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / "template/.github/workflows"
REVIEW = WORKFLOWS / "ai-review.yml"
UPDATE = WORKFLOWS / "check-{{ package_name }}-updates.yml.jinja"
WRITER = ROOT / "template/scripts/update_evidence.dart"
INDEX = ROOT / "template/scripts/src/update_changelog.dart.jinja"

FETCH = "Fetch the update's evidence"
PREPARE = "Prepare the evidence"
COLLECT = "Collect the findings (OpenCode)"
SAY = "Say what became of the update's evidence"
COMPOSE = "Compose the comment"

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
if args[:2] == ["pr", "view"]:
    if answers["pr"] is None:
        sys.exit("gh: HTTP 502")
    answer({name: answers["pr"][name] for name in option("--json").split(",")})
assert args[0] == "api", args
if answers["api"].get(args[1]) is None:
    print("gh: Not Found (HTTP 404): " + args[1], file=sys.stderr)
    sys.exit(1)
answer(answers["api"][args[1]])
"""


def script(name, workflow=REVIEW):
    """The `run:` block of the step called [name]."""
    text = workflow.read_text(encoding="utf-8")
    parts = text.split(f"      - name: {name}\n")
    assert len(parts) == 2, f"one step is called {name!r}, found {len(parts) - 1}"
    lines = []
    for line in parts[1].split("        run: |\n", 1)[1].splitlines():
        if line.strip() and not line.startswith(" " * 10):
            break
        lines.append(line[10:])
    return "\n".join(lines) + "\n"


def sentence(run_id):
    """What the update workflow writes about its evidence, for one of its runs."""
    text = UPDATE.read_text(encoding="utf-8")
    template = re.search(r"format\('(\*\*Evidence\*\*: .+?)', github\.server_url", text)[1]
    for i, value in enumerate(("https://github.com", "owner/project", str(run_id))):
        template = template.replace("{%d}" % i, value)
    return template


def index(version):
    """The index `make update-evidence` writes, as far as the review reads it."""
    first = re.search(r"'(# What the update to \$version changed)'", INDEX.read_text(encoding="utf-8"))
    return first[1].replace("$version", version) + "\n\nThe range: `v1.0.0`...`" + version + "`\n"


def lock(*packages):
    out = "version = 4\n"
    for name, version, source in packages:
        out += f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
        if source:
            out += f'source = "{source}"\n'
    return out


REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"
RATCHET = "git+https://github.com/other/ratchet?tag=v1#"
RUN = "repos/owner/project/actions/runs/7"
UPDATE_RUN = {
    "repository": {"full_name": "owner/project"},
    "head_repository": {"full_name": "owner/project"},
    "head_branch": "main",
    "event": "schedule",
    "path": ".github/workflows/check-library-updates.yml",
}
COMPARE = "repos/owner/project/compare/b...h"
RELEASED = "repos/owner/project/contents/rust/Cargo.lock?ref=v1.2.0"


@unittest.skipIf(
    shutil.which("jq") is None and not os.environ.get("CI"), "needs jq, as gh has one"
)
class Steps(unittest.TestCase):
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
        self.output = self.here / "output"

    def run_step(self, name, answers=None, **env):
        """Runs one step in the checkout; its exit code, log and outputs."""
        (self.here / "answers.json").write_text(json.dumps(answers or {"pr": None, "api": {}}))
        self.output.write_text("")
        done = subprocess.run(
            ["bash", "-e", "-c", script(name)],
            capture_output=True,
            text=True,
            cwd=self.tree,
            env={
                "PATH": f"{self.here / 'bin'}:{os.environ['PATH']}",
                "FAKE_GH": str(self.here),
                "RUNNER_TEMP": str(self.temp),
                "GITHUB_OUTPUT": str(self.output),
                "GH_REPO": "owner/project",
                "PR": "5",
                **env,
            },
        )
        written = [line.split("=", 1) for line in self.output.read_text().splitlines()]
        return done.returncode, done.stdout + done.stderr, dict(written)


class Fetch(Steps):
    """What `config` makes of the link in the description of a bot's pull request."""

    def fetch(self, body=None, branch="update-library-v1.1.0", run=UPDATE_RUN, files=None, pr=True):
        if files is not None:
            for name, text in files.items():
                path = self.here / "artifact" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        body = sentence(7) if body is None else body
        answers = {
            "pr": {"body": body, "headRefName": branch} if pr else None,
            "api": {RUN: run} if run else {},
        }
        code, log, out = self.run_step(
            FETCH, answers, SERVER="https://github.com", DEFAULT_BRANCH="main"
        )
        self.assertEqual(code, 0, log)
        return out.get("state"), out.get("note"), log

    FILES = {"README.md": index("v1.1.0"), "upstream-compare.json": "{}", "other-git-deps/r.md": "x"}

    def test_the_run_the_update_workflow_links_is_fetched(self):
        # The description is the workflow's own sentence and the index the
        # script's own first line, read from both: a rewording of either end
        # would leave the reviewer with nothing and no failure to show for it.
        state, note, log = self.fetch(files=self.FILES)
        self.assertEqual((state, note), ("available", "run 7"), log)
        got = self.temp / "update-evidence"
        self.assertEqual(
            sorted(str(p.relative_to(got)) for p in got.rglob("*") if p.is_file()),
            ["README.md", "other-git-deps/r.md"],
        )

    def test_the_branch_is_named_after_the_version_the_index_carries(self):
        text = UPDATE.read_text(encoding="utf-8")
        version = '${{"{{"}} steps.check.outputs.latest_version {{"}}"}}'
        self.assertIn(f"\n          branch: update-{{{{ package_name }}}}-{version}\n", text)
        gather = text.split("- name: Gather the update's evidence\n")[1].split("\n      - ")[0]
        self.assertIn(f"LATEST_VERSION: {version}\n", gather)
        self.assertIn('--version $LATEST_VERSION', gather)

    def test_a_pull_request_that_links_no_run_has_no_evidence_to_miss(self):
        for body in ("", "Adopts a template release.", sentence("seven"), sentence("7a")):
            state, note, _ = self.fetch(body=body, files=self.FILES)
            self.assertEqual((state, note), ("none", ""), body)

    def test_a_run_that_is_not_the_update_workflow_s_is_refused(self):
        for change in (
            {"repository": {"full_name": "other/project"}},
            {"head_repository": {"full_name": "fork/project"}},
            {"head_branch": "someone-s-branch"},
            {"event": "pull_request"},
            {"event": "push"},
            {"path": ".github/workflows/tests.yml"},
            {"path": ".github/workflows/check-library-updates.yml.bak"},
            {"path": "check-library-updates.yml"},
        ):
            state, note, _ = self.fetch(run={**UPDATE_RUN, **change}, files=self.FILES)
            self.assertEqual(state, "unavailable", change)
            self.assertIn("is not a run of the update workflow on main", note)
            self.assertFalse((self.here / "downloads").exists(), change)

    def test_a_run_started_by_hand_counts(self):
        run = {**UPDATE_RUN, "event": "workflow_dispatch"}
        self.assertEqual(self.fetch(run=run, files=self.FILES)[0], "available")

    def test_evidence_about_another_version_is_refused(self):
        for branch, readme in (
            ("update-library-v1.2.0", index("v1.1.0")),
            ("update-library-v1.1.0", index("v1.1.0-rc1")),
            ("someone-s-branch-v1.1.0", index("v1.1.0")),
            ("update-library-v1.1.0", "# Something else\n"),
        ):
            state, note, _ = self.fetch(branch=branch, files={"README.md": readme})
            self.assertEqual(state, "unavailable", (branch, readme))
            self.assertIn("not about the version this branch updates to", note)

    def test_what_cannot_be_read_is_said_and_fails_nothing(self):
        for reason, how in (
            ("description could not be read", {"pr": False}),
            ("could not be read", {"run": None}),
            ("could not be downloaded, or it has expired", {}),
        ):
            state, note, log = self.fetch(**how)
            self.assertEqual(state, "unavailable", reason)
            self.assertIn(reason, note)
            self.assertIn("::warning::The reviewer does not get the update's evidence", log)

    def test_the_answer_a_time_limit_leaves_is_written_first(self):
        self.fetch(files=self.FILES)
        self.assertEqual(self.output.read_text().splitlines()[0], "state=unavailable")


class Prepare(Steps):
    """What the reviewer is told, in `pr-context.md`."""

    DIFF = (
        "diff --git a/CHANGELOG.md b/CHANGELOG.md\n--- a/CHANGELOG.md\n+++ b/CHANGELOG.md\n"
        "+- **library v1.0.0 → v1.1.0** —"
        " [compare](https://github.com/up/library/compare/v1.0.0...v1.1.0).\n"
    )
    WAS = lock(
        ("mine", "1.0.0", None),
        ("gone", "3.0.0", REGISTRY),
        ("moved", "0.1.0", REGISTRY),
        ("twice", "1.0.0", REGISTRY),
        ("ratchet", "1.7.0", RATCHET + "1" * 40),
        ("still", "1.0.0", REGISTRY),
    )
    NOW = lock(
        ("mine", "2.0.0", None),
        ("fresh", "0.9.0", REGISTRY),
        ("moved", "0.2.0", REGISTRY),
        ("twice", "1.0.0", REGISTRY),
        ("twice", "2.0.0", REGISTRY),
        ("ratchet", "1.7.0", RATCHET + "2" * 40),
        ("still", "1.0.0", REGISTRY),
    )

    def prepare(self, bot=True, state="", note="", evidence=None, files=("CHANGELOG.md",), api=None):
        subprocess.run(["git", "init", "-q"], cwd=self.tree, check=True)
        (self.tree / "rust").mkdir(exist_ok=True)
        (self.tree / "rust/Cargo.lock").write_text(self.NOW)
        (self.tree / "CHANGELOG.md").write_text(
            "# Changelog\n\n## [Unreleased]\n\n## [1.2.0] - 2026-01-01\n\n## [1.1.0] - 2025-01-01\n"
        )
        (self.tree / ".copier-answers.yml").write_text("native_repo: up/library\n")
        for name, text in (evidence or {}).items():
            path = self.temp / "update-evidence" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        pr = {
            "author": {"login": "app/bot", "is_bot": bot},
            "labels": [],
            "baseRefName": "main",
            "headRefName": "update-library-v1.1.0",
            "changedFiles": len(files),
            "additions": 1,
            "deletions": 0,
            "files": [{"path": f, "additions": 1, "deletions": 0} for f in files],
            "commits": [],
            "headRefOid": "h",
            "title": "THE TITLE",
            "body": "THE BODY",
        }
        answers = {"pr": pr, "api": {COMPARE: self.DIFF, RELEASED: self.WAS, **(api or {})}}
        code, log, out = self.run_step(
            PREPARE,
            answers,
            AUTHOR_IS_BOT="true" if bot else "false",
            HEAD_SHA="h",
            BASE_SHA="b",
            EVIDENCE_STATE=state,
            EVIDENCE_NOTE=note,
        )
        self.assertEqual(code, 0, log)
        return (self.tree / ".agent-scratch/pr-context.md").read_text(), log, out

    EVIDENCE = {
        "README.md": index("v1.1.0"),
        "upstream-files.md": "modified src/lib.rs\n",
        "other-git-deps/ratchet.md": "the range\n",
    }
    GIVEN = "## What this update changed upstream: `.agent-scratch/evidence/`"
    MISSING = "## What this update changed upstream is not here"

    def test_the_evidence_is_there_and_every_file_is_named(self):
        text, log, out = self.prepare(state="available", note="run 7", evidence=self.EVIDENCE)
        self.assertEqual(out["evidence"], "available")
        self.assertIn(self.GIVEN, text)
        for name in self.EVIDENCE:
            self.assertIn(f"- `.agent-scratch/evidence/{name}` (", text)
            self.assertTrue((self.tree / ".agent-scratch/evidence" / name).exists())
        # The upstream file list is in the evidence, so it is not asked for again.
        self.assertNotIn("## The upstream range the entry links", text)
        self.assertNotIn("::warning::", log)

    def test_each_file_the_text_points_at_is_one_the_script_writes(self):
        written = WRITER.read_text(encoding="utf-8")
        section = script(PREPARE).split("Open the file that settles it:")[1].split("The files:")[0]
        named = re.findall(r"\\`([a-z-]+(?:\.md|\.json|/))\\`", section)
        self.assertGreaterEqual(len(named), 6, named)
        for name in named:
            self.assertIn(f"'{name}", written, "a file the reviewer is sent to and nothing writes")

    def test_evidence_that_could_not_be_had_is_said_with_its_reason(self):
        text, _, out = self.prepare(state="unavailable", note="the artifact has expired")
        self.assertEqual((out["evidence"], out["evidence_note"]), ("unavailable", "the artifact has expired"))
        self.assertIn(self.MISSING, text)
        self.assertIn("could not get it: the artifact has expired.", text)
        self.assertNotIn(self.GIVEN, text)

    def test_what_arrived_decides_and_not_what_was_announced(self):
        # Announced, and lost between the two jobs.
        text, log, out = self.prepare(state="available", note="run 7")
        self.assertEqual(out["evidence"], "unavailable")
        self.assertIn("did not reach the job that reviews", text)
        self.assertIn("::warning::The reviewer does not get the update's evidence", log)

    def test_a_file_the_pull_request_brought_is_not_evidence(self):
        planted = self.tree / ".agent-scratch/evidence/README.md"
        planted.parent.mkdir(parents=True)
        planted.write_text(index("v1.1.0"))
        text, _, out = self.prepare(state="none")
        self.assertEqual(out["evidence"], "none")
        self.assertFalse(planted.exists())
        self.assertNotIn(".agent-scratch/evidence", text)

    def test_no_word_of_evidence_where_none_is_due(self):
        for bot in (True, False):
            text, _, out = self.prepare(bot=bot, state="none" if bot else "")
            self.assertEqual(out["evidence"], "none")
            self.assertNotIn("What this update changed upstream", text)

    def test_the_upstream_list_is_still_fetched_without_evidence(self):
        api = {
            "repos/up/library/compare/v1.0.0...v1.1.0": {
                "total_commits": 1,
                "files": [{"status": "modified", "additions": 2, "deletions": 1, "filename": "src/lib.rs"}],
            }
        }
        text, _, _ = self.prepare(state="unavailable", note="gone", api=api)
        self.assertIn("## The upstream range the entry links", text)
        self.assertIn("- modified +2/-1 `src/lib.rs`", text)

    def test_the_lock_moves_are_those_since_the_last_release(self):
        for bot in (True, False):
            text, _, _ = self.prepare(bot=bot, state="none" if bot else "")
            section = text.split("## How `rust/Cargo.lock` moved since the last release")[1]
            self.assertIn("From `v1.2.0` to the head of this pull request.", section)
            self.assertIn(
                "Moved (3):\n\n- `moved`: 0.1.0 → 0.2.0\n"
                "- `ratchet`: 1.7.0 (other/ratchet @1111111) → 1.7.0 (other/ratchet @2222222)\n"
                "- `twice`: 1.0.0 → 1.0.0, 2.0.0\n",
                section,
            )
            self.assertIn("New to the graph (1):\n\n- `fresh` 0.9.0\n", section)
            self.assertIn("Gone from it (1):\n\n- `gone` 3.0.0\n", section)
            self.assertNotIn("`mine`", section)
            self.assertNotIn("`still`", section)

    def test_the_lock_moves_are_given_only_with_a_changelog_entry(self):
        text, _, _ = self.prepare(files=("rust/Cargo.lock",), state="none")
        self.assertNotIn("moved since the last release", text)

    def test_a_release_whose_lock_file_cannot_be_read_settles_nothing(self):
        for broken in (None, "not a lock file ["):
            text, log, _ = self.prepare(state="none", api={RELEASED: broken})
            self.assertIn("Not known: the lock file of `v1.2.0` could not be compared", text)
            self.assertIn("::warning::Could not compare rust/Cargo.lock with v1.2.0's", log)

    def test_only_a_person_s_description_is_shown(self):
        self.assertIn("THE BODY", self.prepare(bot=False)[0])
        text, _, _ = self.prepare(bot=True, state="none")
        self.assertNotIn("THE BODY", text)
        self.assertNotIn("THE TITLE", text)


class Said(Steps):
    """What a reader is told the reviewer looked at."""

    FILES = ("README.md", "lockfile.md", "other-git-deps/ratchet.md", "upstream-patches.md")

    def said(self, *calls, evidence="available", note="", reply=None, transcript=True):
        """The line for a reader, from a transcript with these tool calls."""
        for name in self.FILES if evidence == "available" else ():
            path = self.tree / ".agent-scratch/evidence" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        reply = reply or {"status": "clean", "findings": []}
        (self.tree / ".agent-scratch").mkdir(exist_ok=True)
        (self.tree / ".agent-scratch/pr.diff").write_text("")
        if transcript:
            (self.temp / "review.log").write_text(
                "".join(f"\x1b[0m{call}\x1b[0m\n" for call in calls)
                + f"<<<FINDINGS>>>\n{json.dumps(reply)}\n<<<END_FINDINGS>>>\n"
            )
            code, log, _ = self.run_step(COLLECT)
            self.assertEqual(code, 0, log)
        else:
            (self.temp / "findings.json").write_text(json.dumps(reply))
        code, log, out = self.run_step(SAY, EVIDENCE=evidence, NOTE=note)
        self.assertEqual(code, 0, log)
        findings = json.loads((self.temp / "findings.json").read_text())
        self.assertEqual(findings.get("update_evidence"), out.get("line"))
        return out.get("line"), log

    def test_what_was_opened_searched_and_left_alone(self):
        line, log = self.said(
            "→ Read .agent-scratch/evidence/README.md",
            "→ Read .agent-scratch/evidence/other-git-deps/ratchet.md [limit=300, offset=1]",
            '✱ Grep "wipe|zeroize" in .agent-scratch/evidence/upstream-patches.md · 3 matches',
        )
        self.assertEqual(
            line,
            "opened `other-git-deps/ratchet.md`; searched only `upstream-patches.md`; "
            "**not opened** `lockfile.md`",
        )
        self.assertNotIn("::warning::", log)

    def test_a_search_of_the_directory_counts_for_its_files(self):
        self.assertEqual(
            self.said('✱ Grep "a" in .agent-scratch/evidence · 1 match')[0],
            "searched only `lockfile.md`, `other-git-deps/ratchet.md`, `upstream-patches.md`",
        )
        self.assertEqual(
            self.said('✱ Grep "a" in .agent-scratch/evidence/other-git-deps · 1 match')[0],
            "searched only `other-git-deps/ratchet.md`; "
            "**not opened** `lockfile.md`, `upstream-patches.md`",
        )

    def test_evidence_nobody_opened_is_a_warning(self):
        # The index alone settles nothing, and neither does a file of the same
        # name elsewhere in the repository.
        for calls in ((), ("→ Read .agent-scratch/evidence/README.md", "→ Read rust/lockfile.md")):
            line, log = self.said(*calls)
            self.assertIn("**not opened**, so what the entry says about upstream was not checked", line)
            self.assertIn("::warning::The reviewer was given the update's evidence and opened none", log)

    def test_evidence_that_was_not_there(self):
        line, _ = self.said(evidence="unavailable", note="the artifact has expired")
        self.assertEqual(
            line,
            "not available (the artifact has expired), so what the entry says about upstream "
            "was not checked",
        )

    def test_nothing_is_said_where_no_evidence_was_due(self):
        self.assertIsNone(self.said(evidence="none")[0])

    def test_the_reviewer_cannot_say_it_itself(self):
        claim = {"status": "clean", "findings": [], "update_evidence": "opened everything"}
        self.assertIsNone(self.said(evidence="none", reply=claim)[0])
        self.assertNotIn("everything", self.said(reply=claim)[0])

    def test_an_engine_without_a_transcript_promises_nothing(self):
        self.assertIn("leaves no transcript to show what it opened", self.said(transcript=False)[0])

    def comment(self, evidence):
        reply = {"status": "clean", "findings": [], "update_evidence": evidence}
        (self.temp / "review").mkdir(exist_ok=True)
        (self.temp / "review/findings.json").write_text(json.dumps(reply))
        code, log, _ = self.run_step(COMPOSE, MODEL="m", ENGINE="e", SHA="0" * 40)
        self.assertEqual(code, 0, log)
        return (self.temp / "comment.md").read_text()

    def test_the_comment_carries_the_line_in_one_cell(self):
        row = "| Upstream evidence | opened `a.md` |"
        self.assertIn(f"\n{row}\n\nThis is an agent", self.comment("opened `a.md`"))
        self.assertIn(
            "\n| Upstream evidence | a \\| b `c\\|d` &lt;details> &#64;someone |\n",
            self.comment("a | b `c|d`\n<details> @someone"),
        )
        self.assertNotIn("Upstream evidence", self.comment(None))


if __name__ == "__main__":
    unittest.main()
