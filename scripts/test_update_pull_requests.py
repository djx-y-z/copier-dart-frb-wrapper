"""Which update pull requests the two update workflows open, and which they close.

Both run every day, unattended. A mistake in the first half is a pull request
for an update that is in already; one in the second closes somebody's work.
The steps are run as bash gets them, with a stand-in for `gh`.
"""

import json
import re
import unittest

from workflow_steps import WORKFLOWS, StepCase

AGAIN = "Check that it was not merged meanwhile"
ANSWERS = "repos/owner/project/contents/.copier-answers.yml?ref="
BOT = [{"authors": [{"login": "update-bot[bot]"}], "messageBody": ""}]


class Both:
    """The rule the two workflows share: "Change the two together"."""

    def pin(self, version):
        """`.copier-answers.yml` with this workflow's version, among other lines."""
        return f"_src_path: gh:o/t\n{self.key}: {version}\nother_{self.key}: v9.9.9\n"

    def pr(self, number, version, **fields):
        return {
            "number": number,
            "headRefName": self.prefix + version,
            "baseRefName": "trunk",
            "labels": [],
            "isCrossRepository": False,
            "commits": BOT,
            **fields,
        }

    def head(self, step):
        """What stands above the script of [step], as GitHub reads it."""
        text = self.workflow.read_text(encoding="utf-8")
        text = text.replace('{{"{{"}}', "{{").replace('{{"}}"}}', "}}")
        return text.split(f"- name: {step}\n")[1].split("      - name: ")[0].split(" run: |\n")[0]

    def proposes(self, *prs, pinned="v1.0.0", force="false", step="Check for existing update PR"):
        """What [step] decides about v1.1.0 in a run on a branch that has [pinned] by now.

        The default branch has v1.1.0, which is nothing to a run on another one.
        """
        api = {f"{ANSWERS}trunk": self.pin("v1.1.0"), f"{ANSWERS}release/1.0": pinned and self.pin(pinned)}
        code, self.log, out = self.run_step(
            step,
            {"prs": list(prs), "api": api},
            REF="release/1.0",
            LATEST_VERSION="v1.1.0",
            FORCE_UPDATE=force,
        )
        self.assertEqual(code, 0, self.log)
        return out

    def closes(self, *prs, default="v1.1.0", dry_run="false", branch="trunk"):
        """What a run closes that knows v1.1.0 as the newest version.

        [default] is the version the default branch has, [branch] what it is called.
        """
        api = {
            "repos/owner/project": branch and {"default_branch": branch},
            f"{ANSWERS}{branch}": default and self.pin(default),
        }
        closed = self.here / "closed"
        closed.unlink(missing_ok=True)
        code, self.log, _ = self.run_step(
            self.closing,
            {"prs": list(prs), "api": api},
            LATEST_VERSION="v1.1.0",
            BRANCH_PREFIX=self.prefix,
            DRY_RUN=dry_run,
        )
        self.assertEqual(code, 0, self.log)
        self.comments = dict(map(json.loads, closed.read_text().splitlines())) if closed.exists() else {}
        return sorted(self.comments)

    def test_an_update_nobody_proposed_is_built(self):
        self.assertEqual(self.proposes(self.pr(1, "v1.0.5")), {"skip": "false"})

    def test_one_that_is_open_is_left_alone_unless_forced(self):
        self.assertEqual(self.proposes(self.pr(1, "v1.1.0")), {"skip": "true"})
        self.assertEqual(self.proposes(self.pr(1, "v1.1.0"), force="true"), {"skip": "false"})

    def test_one_merged_after_the_checkout_is_not_opened_again(self):
        # Forced or not: a run started a minute later would find nothing to update.
        for force in ("true", "false"):
            for pinned in ("v1.1.0", "'v1.1.0'", '"v1.1.0"'):
                merged = self.proposes(pinned=pinned, force=force)
                self.assertEqual(merged, {"skip": "true", "merged": "true"})
        self.assertIn("release/1.0 got v1.1.0", self.log)

    def test_a_branch_that_cannot_be_read_stops_nothing(self):
        for step, nothing in (("Check for existing update PR", {"skip": "false"}), (AGAIN, {})):
            self.assertEqual(self.proposes(pinned=None, step=step), nothing)
            self.assertIn("::warning::", self.log)
            # A project that follows no upstream crate names no version there.
            self.assertEqual(self.proposes(pinned="''", step=step), nothing)

    def test_one_merged_while_the_run_was_updating_is_not_opened_either(self):
        self.assertEqual(self.proposes(step=AGAIN), {})
        self.assertEqual(self.proposes(pinned="v1.1.0", step=AGAIN), {"merged": "true"})
        for step in self.opening:
            self.assertIn("&& steps.still.outputs.merged != 'true'\n", self.head(step))

    def test_what_is_asked_about_is_the_branch_of_the_run(self):
        for step in ("Check for existing update PR", AGAIN):
            self.assertIn(" REF: ${{ github.ref_name }}\n", self.head(step))

    def test_the_summary_of_such_a_run_does_not_claim_a_pull_request(self):
        merged = "steps.existing.outputs.merged || steps.still.outputs.merged"
        self.assertIn(f" MERGED: ${{{{ {merged} }}}}\n", self.head("Summary"))
        for skipped in ("true", "false"):
            code, log, _ = self.run_step(
                "Summary",
                MERGED="true",
                SKIP_EXISTING=skipped,
                NEEDS_UPDATE="true",
                LATEST_VERSION="v1.1.0",
            )
            self.assertEqual(code, 0, log)
            self.assertIn("## Already Merged\n\n**v1.1.0** was merged", self.summary.read_text())
            self.assertEqual(self.summary.read_text().count("## "), 1)

    def test_older_ones_go_when_a_newer_one_is_proposed(self):
        # Whatever branch the run was started on: the newest version may be the
        # one it has checked out, and its pull request is still wanted.
        prs = [self.pr(1, "v1.0.4"), self.pr(2, "v1.1.0"), self.pr(3, "v1.2.0")]
        self.assertEqual(self.closes(*prs, default="v1.0.0"), [1])
        self.assertIn("Superseded by the update to `v1.1.0`", self.comments[1])

    def test_with_nothing_to_update_what_the_default_branch_has_is_closed(self):
        self.assertNotIn(" if:", self.head(self.closing))
        prs = [self.pr(1, "v1.0.4"), self.pr(2, "v1.1.0"), self.pr(3, "v1.2.0")]
        self.assertEqual(self.closes(*prs), [1, 2])
        for number in (1, 2):
            self.assertIn("The default branch is at `v1.1.0`", self.comments[number])

    def test_a_newest_version_that_nothing_proposes_supersedes_none(self):
        prs = [self.pr(1, "v1.0.3"), self.pr(2, "v1.0.4"), self.pr(3, "v1.0.9")]
        self.assertEqual(self.closes(*prs, default="v1.0.4"), [1, 2])
        self.assertIn("The default branch is at `v1.0.4`", self.comments[1])
        # A fork's branch of that name proposes nothing, and is not the bot's to close.
        forks = [self.pr(4, "v1.1.0", isCrossRepository=True)]
        forks.append(self.pr(5, "v1.0.2", isCrossRepository=True))
        self.assertEqual(self.closes(prs[2], *forks, default="v1.0.4"), [])

    def test_one_into_another_branch_neither_goes_nor_counts(self):
        # A run started by hand on a release branch opens its pull request there.
        there = [self.pr(1, "v1.0.4", baseRefName="release/1.0")]
        there.append(self.pr(2, "v1.1.0", baseRefName="release/1.0"))
        self.assertEqual(self.closes(*there), [])
        self.assertEqual(self.closes(*there, self.pr(3, "v1.0.4"), default="v1.0.0"), [])

    def test_without_the_default_branch_nothing_is_closed(self):
        prs = [self.pr(1, "v1.0.4"), self.pr(2, "v1.1.0")]
        for unreadable in ({"default": None}, {"branch": None}):
            self.assertEqual(self.closes(*prs, **unreadable), [])
            self.assertIn("::warning::", self.log)

    def test_work_that_is_not_the_bot_s_is_never_closed(self):
        trailer = "body\n\nrepair-build: 0123abc (agent)\n"
        theirs = [
            {"commits": [*BOT, {"authors": [{"login": "someone"}]}]},
            {"commits": [{"authors": [{"name": "Some One"}]}]},
            {"commits": [{**BOT[0], "messageBody": trailer}]},
            {"commits": []},
            {"labels": [{"name": "agent-repaired"}]},
        ]
        prs = [self.pr(i, "v1.0.4", **fields) for i, fields in enumerate(theirs)]
        prs += [self.pr(10 + i, "v1.1.0", **fields) for i, fields in enumerate(theirs)]
        self.assertEqual(self.closes(*prs), [])
        self.assertEqual(self.summary.read_text().count("- #"), len(prs))
        self.assertIn("Left open", self.summary.read_text())

    def test_a_rehearsal_closes_nothing(self):
        self.assertEqual(self.closes(self.pr(1, "v1.0.4"), dry_run="true"), [])
        self.assertIn("Dry run", self.summary.read_text())
        self.assertIn("#1", self.summary.read_text())

    def test_a_day_with_nothing_to_close_says_nothing(self):
        self.closes(self.pr(1, "v1.2.0"), self.pr(2, "v1.1.0-rc.1"))
        self.assertEqual(self.summary.read_text(), "")


class Template(Both, StepCase):
    """`check-template-updates.yml`."""

    workflow = WORKFLOWS / "check-template-updates.yml.jinja"
    prefix, key = "update-template-", "_commit"
    closing = "Close superseded template update pull requests"
    opening = ("Create Pull Request", "Verify a PR was opened")

    def test_the_pull_request_reads_only_what_the_script_writes(self):
        # A name one letter off reads as an empty string, and an empty list says
        # something there: that nothing the package ships has changed.
        script = WORKFLOWS.parents[1] / "scripts/src/update_template.dart"
        written = re.findall(r"writeln\(\s*'(\w+)(?:=|<<)", script.read_text(encoding="utf-8"))
        text = self.workflow.read_text(encoding="utf-8")
        read = set(re.findall(r"steps\.update\.outputs\.(\w+)", text))
        self.assertIn("shipped_paths", read)
        self.assertEqual(read - set(written), set())


class Upstream(Both, StepCase):
    """`check-<package>-updates.yml`, and what it alone asks of a pull request."""

    workflow = WORKFLOWS / "check-{{ package_name }}-updates.yml.jinja"
    answers = {"package_name": "library", "native_library_name": "native"}
    prefix, key = "update-library-", "upstream_version"
    closing = "Close superseded update pull requests"
    opening = ("Create Pull Request",)

    def test_older_ones_stay_until_the_newer_one_works(self):
        older = self.pr(1, "v1.0.4")
        for label in ("cargo-toml-failed", "cargo-lock-failed", "codegen-failed", "compile-failed"):
            failed = self.pr(2, "v1.1.0", labels=[{"name": label}])
            self.assertEqual(self.closes(older, failed, default="v1.0.0"), [], label)
        # Once the version is in, how its pull request went does not matter.
        self.assertEqual(self.closes(older, failed), [1, 2])

    def test_a_version_under_another_prefix_is_not_compared(self):
        self.assertEqual(self.closes(self.pr(1, "release-v1.0.4")), [])


if __name__ == "__main__":
    unittest.main()
