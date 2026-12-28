"""What the build repair says about the API it changed, and when that waits for a person.

The agent cannot be run here. The steps after it can: they measure the
generated half of the public API, and set the label a merge has to stop at.
"""

import json
import subprocess
import unittest

from workflow_steps import WORKFLOWS, StepCase

BEFORE = "/// Signs.\nvoid sign({required String message});\n"
COMMENT = "/// Signs [message].\nvoid sign({required String message});\n"
PARAMETER = "/// Signs.\nvoid sign({\n  required String message,\n  required String by,\n});\n"


class Repair(StepCase):
    workflow = WORKFLOWS / "repair-build.yml.jinja"

    def git(self, *args):
        config = ("user.name=t", "user.email=t@example.com", "commit.gpgsign=false")
        given = [part for value in config for part in ("-c", value)]
        subprocess.run(["git", *given, *args], cwd=self.tree, check=True, capture_output=True)

    def measured(self, after, claimed):
        """What the workflow makes of bindings that read [after], and of the agent's claim."""
        api = self.tree / "lib/src/rust/api/keys.dart"
        if not api.exists():
            api.parent.mkdir(parents=True)
            api.write_text(BEFORE)
            self.git("init", "-q")
            self.git("add", "-A")
            self.git("commit", "-qm", "before")
        api.write_text(after)
        (self.temp / "verdict.json").write_text(json.dumps({"surface": claimed}))
        code, log, out = self.run_step("Decide whether this package's own API moved")
        self.assertEqual(code, 0, log)
        return out["surface"], out["disagreed"]

    def labels(self, surface, disagreed):
        """The labels the pull request gets."""
        code, log, _ = self.run_step(
            "Label what this now is",
            {"pr": {"labels": []}, "api": {}},
            PR_NUMBER="5",
            SURFACE=surface,
            DISAGREED=disagreed,
            CODEGEN_FAILED="false",
            RECOVERED="false",
        )
        self.assertEqual(code, 0, log)
        edit = json.loads((self.here / "edited").read_text())
        return [value for name, value in zip(edit, edit[1:]) if name == "--add-label"]

    def test_the_generated_half_is_measured(self):
        self.assertEqual(self.measured(PARAMETER, "widened"), ("moved", "false"))
        self.assertEqual(self.measured(PARAMETER, "unchanged"), ("moved", "true"))
        self.assertEqual(self.measured(COMMENT, "unchanged"), ("unchanged", "false"))
        self.assertEqual(self.measured(BEFORE, "unknown"), ("unchanged", "false"))

    def test_the_other_half_is_the_agent_s_to_report(self):
        self.assertEqual(self.measured(COMMENT, "widened"), ("unchanged", "true"))

    def test_an_api_that_widened_by_either_account_waits_for_a_person(self):
        both = ["agent-repaired", "needs-decision"]
        self.assertEqual(self.labels("moved", "false"), both)
        self.assertEqual(self.labels("moved", "true"), both)
        self.assertEqual(self.labels("unchanged", "true"), both)
        self.assertEqual(self.labels("unchanged", "false"), ["agent-repaired"])

    def test_a_disagreement_is_reported_only_where_there_is_one(self):
        for disagreed in ("true", "false", ""):
            code, log, _ = self.run_step(
                "Summarise the attempt", SURFACE="unchanged", DISAGREED=disagreed, SHA="0" * 40
            )
            self.assertEqual(code, 0, log)
            said = "said otherwise" in self.summary.read_text()
            self.assertEqual(said, disagreed == "true", disagreed)
            self.assertIn("| Generated Dart API | `unchanged`", self.summary.read_text())


if __name__ == "__main__":
    unittest.main()
