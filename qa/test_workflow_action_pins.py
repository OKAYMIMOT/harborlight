from pathlib import Path
import re
import unittest


class WorkflowActionPinTests(unittest.TestCase):
    def test_all_workflow_actions_use_full_commit_shas(self):
        workflow_dir = Path(__file__).resolve().parents[1] / ".github" / "workflows"
        workflows = sorted(
            path
            for path in workflow_dir.iterdir()
            if path.suffix.lower() in {".yml", ".yaml"}
        )
        self.assertTrue(workflows, "No GitHub Actions workflow files were found.")

        action_uses = []
        for workflow in workflows:
            for line_number, line in enumerate(
                workflow.read_text(encoding="utf-8").splitlines(), start=1
            ):
                match = re.match(r"^\\s*uses:\\s*([^\\s#]+)", line)
                if match:
                    action_uses.append((workflow.name, line_number, match.group(1)))

        self.assertTrue(action_uses, "No workflow action references were found.")
        unpinned = [
            f"{name}:{line}: {reference}"
            for name, line, reference in action_uses
            if reference.startswith("./") is False
            and not re.search(r"@[0-9a-fA-F]{40}$", reference)
        ]
        self.assertEqual(
            unpinned,
            [],
            "Pin every external GitHub Action to a full 40-character commit SHA.",
        )


if __name__ == "__main__":
    unittest.main()
