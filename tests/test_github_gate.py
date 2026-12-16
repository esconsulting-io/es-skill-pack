"""Protect the quiz evidence, stale-commit, and credit carry-forward boundaries."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "skills" / "pr-comprehension-quiz"
sys.path.insert(0, str(ROOT / "scripts"))
import github_gate as gate
import server


class GitHubGateTests(unittest.TestCase):
    def setUp(self):
        self.quiz = server.load_quiz(ROOT / "assets" / "quiz.example.json")
        self.quiz["referenceUrl"] = "https://github.com/example/app/pull/7"
        self.binding = {
            "url": self.quiz["referenceUrl"], "host": "github.com", "repo": "example/app",
            "number": 7, "sha": "a" * 40,
        }
        self.state = {
            "quizId": self.quiz["id"],
            "quizDigest": sha256(json.dumps(self.quiz["questions"], sort_keys=True).encode()).hexdigest(),
            "passedConcepts": [q["id"] for q in self.quiz["questions"]],
            "completed": True, "githubPr": self.binding,
        }

    def test_only_a_verified_full_pass_can_publish(self):
        invalid = [
            {**self.state, "completed": False},
            {**self.state, "passedConcepts": self.state["passedConcepts"][:-1]},
            {**self.state, "quizDigest": "changed"},
            {**self.state, "quizId": "another-quiz"},
        ]
        with patch.object(gate, "gh") as gh:
            for state in invalid:
                with self.subTest(state=state), self.assertRaises(ValueError):
                    gate.publish_pass(self.quiz, state)
            gh.assert_not_called()

    def test_status_is_tied_to_this_pr_and_commit(self):
        with patch.object(gate, "gh", side_effect=[
            {"state": "OPEN", "headRefOid": self.binding["sha"]}, {}
        ]) as gh:
            gate.publish_pass(self.quiz, self.state)
        arguments, keywords = gh.call_args
        self.assertIn("repos/example/app/statuses/" + self.binding["sha"], arguments)
        self.assertEqual(keywords["body"]["context"], "quiz-passed/pr-7")
        self.assertEqual(keywords["body"]["state"], "success")

    def test_commit_changed_during_quiz_cannot_receive_a_pass(self):
        with patch.object(gate, "gh", return_value={"state": "OPEN", "headRefOid": "b" * 40}) as gh:
            with self.assertRaisesRegex(ValueError, "changed during"):
                gate.publish_pass(self.quiz, self.state)
            self.assertEqual(gh.call_count, 1)

    def test_revalidation_preserves_credit_but_must_be_explicit(self):
        before = deepcopy(self.state)
        newer = {**self.binding, "sha": "b" * 40}
        with self.assertRaisesRegex(ValueError, "--revalidate"):
            gate.bind_pr(self.quiz, self.state, newer)
        self.assertEqual(self.state, before)
        gate.bind_pr(self.quiz, self.state, newer, revalidate=True)
        self.assertEqual(self.state["passedConcepts"], before["passedConcepts"])
        self.assertTrue(self.state["completed"])
        self.assertEqual(self.state["githubPr"], newer)
        with self.assertRaisesRegex(ValueError, "another PR"):
            gate.bind_pr({**self.quiz, "referenceUrl": newer["url"] + "1"}, self.state,
                         {**newer, "url": newer["url"] + "1"}, revalidate=True)

    def test_github_failure_preserves_saved_quiz_credit_and_is_visible(self):
        with TemporaryDirectory() as directory:
            server.QUIZ = self.quiz
            server.STATE = deepcopy(self.state)
            server.RESULT_PATH = Path(directory) / "result.json"
            server.save_state()
            before = server.RESULT_PATH.read_bytes()
            server.GITHUB_GATE = {"state": "waiting"}
            with patch.object(server, "publish_pass", side_effect=RuntimeError("GitHub unavailable")) as publish:
                server.record_github_pass()
                deadline = time.monotonic() + 2
                while server.GITHUB_GATE["state"] == "publishing" and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(server.GITHUB_GATE["state"], "error")
                self.assertEqual(server.RESULT_PATH.read_bytes(), before)
                server.record_github_pass()
                publish.assert_called_once()
            server.GITHUB_GATE = {"state": "disabled"}


if __name__ == "__main__":
    unittest.main()
