from pathlib import Path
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
                stripped = line.strip()
                if stripped.startswith("uses:"):
                    reference = stripped.split(":", 1)[1].strip().split()[0]
                    action_uses.append((workflow.name, line_number, reference))

        self.assertTrue(action_uses, "No workflow action references were found.")
        unpinned = []
        for name, line, reference in action_uses:
            if reference.startswith("./"):
                continue
            if "@" not in reference:
                unpinned.append(f"{name}:{line}: {reference}")
                continue
            revision = reference.rsplit("@", 1)[1]
            if len(revision) != 40 or any(
                character not in "0123456789abcdefABCDEF" for character in revision
            ):
                unpinned.append(f"{name}:{line}: {reference}")

        self.assertEqual(
            unpinned,
            [],
            "Pin every external GitHub Action to a full 40-character commit SHA.",
        )


if __name__ == "__main__":
    unittest.main()
