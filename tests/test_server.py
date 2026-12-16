"""Exercise immediate feedback and saved credit through isolated HTTP requests."""

import json
import importlib.util
import errno
from copy import deepcopy
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SKILL_ROOT = Path(__file__).resolve().parents[1] / "skills" / "pr-comprehension-quiz"
sys.path.insert(0, str(SKILL_ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("quiz_server", SKILL_ROOT / "scripts" / "server.py")
quiz = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quiz)


class QuizServerTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        quiz.QUIZ = quiz.load_quiz(SKILL_ROOT / "assets" / "quiz.example.json")
        quiz.ASSET_ROOT = Path(self.directory.name) / "assets"
        quiz.ASSET_ROOT.mkdir()
        quiz.RESULT_PATH = Path(self.directory.name) / "result.json"
        quiz.STATE = quiz.initial_state([])
        quiz.save_state()
        self.server = quiz.ThreadingHTTPServer(("127.0.0.1", 0), quiz.Handler)
        quiz.PORT = self.server.server_port
        self.origin = f"http://localhost:{quiz.PORT}"
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.directory.cleanup()

    def get_json(self, path):
        with urlopen(self.origin + path, timeout=2) as response:
            return json.load(response)

    def post(self, path, submission):
        request = Request(
            self.origin + path,
            data=json.dumps(submission).encode(),
            headers={"Content-Type": "application/json", "Origin": self.origin},
        )
        with urlopen(request, timeout=2) as response:
            return json.load(response)

    def answer(self, question, variant_index=0, correct=True, practice=False):
        variant = question["variants"][variant_index % len(question["variants"])]
        selected = variant["answer"] if correct else (variant["answer"] + 1) % len(variant["choices"])
        return self.post("/practice-submit" if practice else "/submit", {
            "questionId": question["id"],
            "revision": variant_index,
            "answer": selected,
        })

    def pass_official_quiz(self):
        for question in quiz.QUIZ["questions"]:
            self.answer(question)
        self.assertTrue(self.get_json("/status")["completed"])
        return quiz.RESULT_PATH.read_bytes()

    def test_idle_browser_connection_does_not_block_other_requests(self):
        with socket.create_connection(("localhost", quiz.PORT), timeout=2):
            self.assertEqual(self.get_json("/status")["passed"], 0)
            self.assertEqual(len(self.get_json("/quiz")["questions"]), len(quiz.QUIZ["questions"]))

    def test_bundled_browser_page_is_served(self):
        with urlopen(self.origin, timeout=2) as response:
            self.assertEqual(response.read(), (SKILL_ROOT / "assets" / "index.html").read_bytes())

    def test_only_official_completion_publishes_and_the_browser_need_not_wait(self):
        started, release = Event(), Event()

        def delayed_publish(*_):
            started.set()
            release.wait(2)

        quiz.GITHUB_GATE = {"state": "waiting"}
        try:
            with patch.object(quiz, "publish_pass", side_effect=delayed_publish) as publish:
                for question in quiz.QUIZ["questions"][:-1]:
                    self.answer(question)
                publish.assert_not_called()
                result = self.answer(quiz.QUIZ["questions"][-1])
                self.assertTrue(result["progress"]["completed"])
                self.assertTrue(started.wait(1))
                self.assertEqual(result["progress"]["githubGate"]["state"], "publishing")
                before = quiz.RESULT_PATH.read_bytes()
                self.answer(quiz.QUIZ["questions"][0], variant_index=1, practice=True)
                self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)
                publish.assert_called_once()
                release.set()
                deadline = time.monotonic() + 2
                while quiz.GITHUB_GATE["state"] == "publishing" and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(self.get_json("/status")["githubGate"]["state"], "passed")
        finally:
            release.set()
            quiz.GITHUB_GATE = {"state": "disabled"}

    def test_saved_pass_survives_restart(self):
        before = self.pass_official_quiz()
        quiz.STATE = quiz.initial_state([])
        self.assertTrue(self.get_json("/status")["completed"])
        self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)

    def test_changed_questions_cannot_reuse_saved_credit(self):
        self.pass_official_quiz()
        quiz.QUIZ = deepcopy(quiz.QUIZ)
        quiz.QUIZ["questions"][0]["variants"][0]["prompt"] = "A materially revised question"
        with self.assertRaisesRegex(ValueError, "Questions changed"):
            quiz.initial_state([])

    def test_credit_is_only_accepted_for_known_concepts_before_progress_exists(self):
        with self.assertRaisesRegex(ValueError, "Progress already exists"):
            quiz.initial_state([quiz.QUIZ["questions"][0]["id"]])
        quiz.RESULT_PATH.unlink()
        with self.assertRaisesRegex(ValueError, "Unknown credited concepts"):
            quiz.initial_state(["unknown-concept"])
        credited = quiz.QUIZ["questions"][0]["id"]
        quiz.STATE = quiz.initial_state([credited])
        quiz.save_state()
        self.assertEqual(quiz.STATE["passedConcepts"], [credited])
        self.assertFalse(quiz.STATE["completed"])
        self.assertNotIn(credited, {q["id"] for q in self.get_json("/quiz")["questions"]})

    def test_feedback_is_immediate_and_does_not_reveal_other_answer_keys(self):
        public = self.get_json("/quiz")
        self.assertEqual(public["glossary"], quiz.QUIZ["glossary"])
        for question in public["questions"]:
            self.assertNotIn("answer", question)
            self.assertNotIn("explanation", question)
            self.assertNotIn("flashcard", question)
        question = quiz.QUIZ["questions"][0]
        self.assertEqual(public["questions"][0]["aids"], question["variants"][0]["aids"])
        result = self.answer(question)
        self.assertTrue(result["feedback"]["correct"])
        self.assertEqual(result["feedback"]["explanation"], question["variants"][0]["explanation"])
        self.assertIsNone(result["feedback"]["flashcard"])
        self.assertEqual(result["progress"]["passed"], 1)
        self.assertFalse(result["progress"]["completed"])
        self.assertEqual(quiz.initial_state([])["passedConcepts"], [question["id"]])

    def test_missed_answer_returns_flashcard_and_requires_a_fresh_question(self):
        question = quiz.QUIZ["questions"][0]
        result = self.answer(question, correct=False)
        self.assertFalse(result["feedback"]["correct"])
        self.assertEqual(result["feedback"]["flashcard"], question["flashcard"])
        self.assertEqual(result["progress"]["passed"], 0)
        public = self.get_json("/quiz")
        self.assertEqual(public["questions"][0]["revision"], 1)
        self.assertEqual(public["questions"][0]["prompt"], question["variants"][1]["prompt"])
        before = quiz.RESULT_PATH.read_bytes()
        with self.assertRaises(HTTPError) as error:
            self.answer(question)
        self.assertEqual(error.exception.code, 409)
        self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)
        self.answer(question, variant_index=1)
        for remaining in quiz.QUIZ["questions"][1:]:
            self.answer(remaining)
        self.assertTrue(self.get_json("/status")["completed"])

    def test_already_credited_question_cannot_be_submitted_twice(self):
        question = quiz.QUIZ["questions"][0]
        self.answer(question)
        before = quiz.RESULT_PATH.read_bytes()
        with self.assertRaises(HTTPError) as error:
            self.answer(question)
        self.assertEqual(error.exception.code, 409)
        self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)

    def test_old_submission_stays_stale_when_question_variants_wrap(self):
        question = quiz.QUIZ["questions"][0]
        self.answer(question, correct=False)
        self.answer(question, variant_index=1, correct=False)
        before = quiz.RESULT_PATH.read_bytes()
        with self.assertRaises(HTTPError) as error:
            self.answer(question)
        self.assertEqual(error.exception.code, 409)
        self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)
        self.assertTrue(self.answer(question, variant_index=2)["feedback"]["correct"])

    def test_invalid_answers_do_not_change_progress(self):
        question = quiz.QUIZ["questions"][0]
        before = quiz.RESULT_PATH.read_bytes()
        for selected in [None, True, -1, 99, "0"]:
            with self.subTest(answer=selected):
                with self.assertRaises(HTTPError) as error:
                    self.post("/submit", {"questionId": question["id"], "revision": 0, "answer": selected})
                self.assertEqual(error.exception.code, 400)
                self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)

    def test_practice_requires_an_official_pass(self):
        before = quiz.RESULT_PATH.read_bytes()
        with self.assertRaises(HTTPError) as error:
            self.get_json("/practice-quiz")
        self.assertEqual(error.exception.code, 403)
        with self.assertRaises(HTTPError) as error:
            self.answer(quiz.QUIZ["questions"][0], variant_index=1, practice=True)
        self.assertEqual(error.exception.code, 403)
        self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)

    def test_repeated_practice_feedback_never_changes_the_official_result(self):
        before = self.pass_official_quiz()
        practice = self.get_json("/practice-quiz")
        self.assertTrue(practice["practice"])
        self.assertEqual(practice["passed"], 0)
        self.assertEqual(len(practice["questions"]), len(quiz.QUIZ["questions"]))
        for correct in [False, True, False]:
            for question in quiz.QUIZ["questions"]:
                result = self.answer(question, variant_index=1, correct=correct, practice=True)
                self.assertEqual(result["feedback"]["correct"], correct)
                self.assertIsNone(result["progress"])
                self.assertEqual(quiz.RESULT_PATH.read_bytes(), before)
        fresh = self.get_json("/practice-quiz")
        self.assertFalse(fresh["completed"])
        self.assertEqual(fresh["passed"], 0)
        self.assertEqual(self.get_json("/status")["attempts"], len(quiz.QUIZ["questions"]))

    def test_assets_are_limited_to_images_inside_the_quiz_asset_directory(self):
        image = quiz.ASSET_ROOT / "diagram.svg"
        image.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>')
        secret = Path(self.directory.name) / "outside.svg"
        secret.write_text("private")
        (quiz.ASSET_ROOT / "link.svg").symlink_to(secret)
        with urlopen(self.origin + "/assets/diagram.svg", timeout=2) as response:
            self.assertEqual(response.read(), image.read_bytes())
            self.assertEqual(response.headers["Content-Type"], "image/svg+xml")
            self.assertIn("sandbox", response.headers["Content-Security-Policy"])
        for path in ["/assets/%2e%2e/outside.svg", "/assets/link.svg", "/assets/../result.json"]:
            with self.subTest(path=path):
                with self.assertRaises(HTTPError) as error:
                    urlopen(self.origin + path, timeout=2)
                self.assertEqual(error.exception.code, 404)

    def test_invalid_learning_content_is_rejected_before_serving_a_quiz(self):
        path = Path(self.directory.name) / "quiz.json"
        question = quiz.QUIZ["questions"][0]
        question["variants"][0]["aids"] = [{"type": "image", "src": "https://example.com/private.svg", "alt": "Diagram"}]
        path.write_text(json.dumps(quiz.QUIZ))
        with self.assertRaisesRegex(ValueError, "local images"):
            quiz.load_quiz(path)
        question["variants"][0].pop("aids")
        quiz.QUIZ["glossary"] = [{"term": "API", "definition": None}]
        path.write_text(json.dumps(quiz.QUIZ))
        with self.assertRaisesRegex(ValueError, "term and definition"):
            quiz.load_quiz(path)


class QuizPortTests(unittest.TestCase):
    def test_simultaneous_quizzes_use_distinct_ports_in_the_quiz_range(self):
        with quiz.create_server() as first, quiz.create_server() as second:
            self.assertIn(first.server_port, range(18400, 18500))
            self.assertIn(second.server_port, range(18400, 18500))
            self.assertNotEqual(second.server_port, first.server_port)

    def test_explicit_port_is_used_and_a_collision_does_not_switch_ports(self):
        with quiz.create_server(0) as server:
            self.assertGreater(server.server_port, 0)
            with self.assertRaises(OSError) as error:
                quiz.create_server(server.server_port)
            self.assertEqual(error.exception.errno, errno.EADDRINUSE)

    def test_exhaustion_is_clear_and_other_bind_errors_are_not_skipped(self):
        with patch.object(quiz, "ThreadingHTTPServer", side_effect=OSError(errno.EADDRINUSE, "Busy")):
            with self.assertRaisesRegex(OSError, "18400–18499 are busy"):
                quiz.create_server()
        with patch.object(quiz, "ThreadingHTTPServer", side_effect=PermissionError(errno.EACCES, "Denied")):
            with self.assertRaises(PermissionError):
                quiz.create_server()


if __name__ == "__main__":
    unittest.main()
