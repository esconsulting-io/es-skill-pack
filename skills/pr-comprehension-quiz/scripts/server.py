"""Serve one local comprehension quiz and persist verified concept credits."""

import argparse
from copy import deepcopy
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from hashlib import sha256
import json
import mimetypes
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock, Thread
import time
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen

from github_gate import bind_pr, publish_pass, resolve_pr


TEMPLATE_ROOT = Path(__file__).resolve().parent.parent / "assets"
# Keep the page paired with this process's API when an installed skill is updated.
TEMPLATE_HTML = (TEMPLATE_ROOT / "index.html").read_bytes()
QUIZ = None
RESULT_PATH = None
STATE = None
PORT = None
ASSET_ROOT = None
STATE_LOCK = Lock()
GITHUB_GATE = {"state": "disabled"}


def record_github_pass():
    """Keep optional GitHub failures separate from saved quiz credit."""
    global GITHUB_GATE
    if GITHUB_GATE["state"] != "waiting" or not STATE["completed"]:
        return
    GITHUB_GATE = {"state": "publishing"}
    quiz, state = deepcopy(QUIZ), deepcopy(STATE)

    def publish():
        global GITHUB_GATE
        try:
            publish_pass(quiz, state)
        except Exception as error:
            GITHUB_GATE = {"state": "error", "message": str(error)}
            print("Quiz pass is saved, but GitHub recording failed: " + str(error), flush=True)
        else:
            GITHUB_GATE = {"state": "passed"}

    Thread(target=publish, daemon=True).start()


def validate_aids(content):
    """Reject malformed authored aids before they can interrupt answer feedback."""
    aids = content.get("aids", [])
    if not isinstance(aids, list):
        raise ValueError("Learning aids must be an array")
    for aid in aids:
        if not isinstance(aid, dict):
            raise ValueError("Each learning aid must be an object")
        kind = aid.get("type")
        if kind == "example":
            valid = isinstance(aid.get("text"), str) and bool(aid["text"])
        elif kind == "steps":
            valid = isinstance(aid.get("steps"), list) and bool(aid["steps"])
            valid = valid and all(isinstance(step, str) and step for step in aid["steps"])
        elif kind == "image":
            valid = all(isinstance(aid.get(key), str) and aid[key] for key in ("src", "alt"))
            valid = valid and aid["src"].startswith(("assets/", "/assets/"))
        else:
            valid = False
        if not valid or any(not isinstance(aid[key], str) for key in ("title", "caption") if key in aid):
            raise ValueError("Use text examples, nonempty text steps, or local images with alt text")


def load_quiz(path):
    quiz = json.loads(path.read_text(encoding="utf-8"))
    if not quiz.get("id") or not quiz.get("questions"):
        raise ValueError("The quiz needs an id and at least one question")
    glossary = quiz.get("glossary", [])
    if not isinstance(glossary, list) or any(
        not isinstance(entry, dict) or not all(
            isinstance(entry.get(key), str) and entry[key] for key in ("term", "definition")
        ) for entry in glossary
    ):
        raise ValueError("Each glossary entry needs a term and definition")

    ids = [question["id"] for question in quiz["questions"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Each quiz concept needs a unique id")
    for question in quiz["questions"]:
        validate_aids(question["flashcard"])
        if len(question["variants"]) < 2:
            raise ValueError(f"Concept {question['id']} needs an initial and retry question")
        for variant in question["variants"]:
            validate_aids(variant)
            if "explanation" in variant and not isinstance(variant["explanation"], str):
                raise ValueError("Answer explanations must be text")
            if len(variant["choices"]) < 2 or not 0 <= variant["answer"] < len(variant["choices"]):
                raise ValueError(f"Concept {question['id']} has an invalid answer")
    return quiz


def initial_state(credited):
    quiz_digest = sha256(json.dumps(QUIZ["questions"], sort_keys=True).encode()).hexdigest()
    if RESULT_PATH.exists():
        if credited:
            raise ValueError("Progress already exists; restart without --credit")
        saved = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
        if saved.get("quizId") != QUIZ["id"]:
            raise ValueError("Progress belongs to another quiz; use a unique quiz directory")
        if saved.get("quizDigest") != quiz_digest:
            raise ValueError("Questions changed after progress was saved; start a new quiz and credit unchanged concepts")
        return saved

    known_ids = {question["id"] for question in QUIZ["questions"]}
    unknown = set(credited) - known_ids
    if unknown:
        raise ValueError(f"Unknown credited concepts: {', '.join(sorted(unknown))}")
    return {
        "quizId": QUIZ["id"],
        "quizDigest": quiz_digest,
        "attempts": 0,
        "passedConcepts": list(dict.fromkeys(credited)),
        "variantIndices": {},
        "completed": len(set(credited)) == len(QUIZ["questions"]),
    }


def write_json_atomic(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def save_state():
    write_json_atomic(RESULT_PATH, STATE)


def practice_state():
    """Start a disposable attempt using the next variant of every concept."""
    return {
        "attempts": 0,
        "passedConcepts": [],
        "variantIndices": {
            question["id"]: STATE["variantIndices"].get(question["id"], 0) + 1
            for question in QUIZ["questions"]
        },
        "completed": False,
    }


def active_questions(state):
    result = []
    for question in QUIZ["questions"]:
        if question["id"] in state["passedConcepts"]:
            continue
        variant_index = state["variantIndices"].get(question["id"], 0)
        variant = question["variants"][variant_index % len(question["variants"])]
        result.append({
            "id": question["id"],
            "revision": variant_index,
            "prompt": variant["prompt"],
            "choices": variant["choices"],
            "aids": variant.get("aids", []),
        })
    return result


def official_progress():
    return {
        "passed": len(STATE["passedConcepts"]),
        "total": len(QUIZ["questions"]),
        "completed": STATE["completed"],
        "githubGate": GITHUB_GATE,
    }


def public_state(state, practice=False):
    return {
        "title": QUIZ["title"],
        "description": QUIZ["description"],
        "referenceUrl": QUIZ.get("referenceUrl"),
        "referenceLabel": QUIZ.get("referenceLabel"),
        "glossary": QUIZ.get("glossary", []),
        "total": len(QUIZ["questions"]),
        "passed": len(state["passedConcepts"]),
        "attempts": state["attempts"],
        "completed": state["completed"],
        "practice": practice,
        "githubGate": GITHUB_GATE,
        "questions": active_questions(practice_state() if practice else state),
    }


class Handler(BaseHTTPRequestHandler):
    def send_json(self, payload, status=200):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        with STATE_LOCK:
            self.handle_get()

    def handle_get(self):
        path = urlsplit(self.path).path
        if path in {"/", "/practice"}:
            data = TEMPLATE_HTML
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        elif path == "/quiz":
            self.send_json(public_state(STATE))
        elif path == "/practice-quiz":
            if not STATE["completed"]:
                self.send_json({"error": "Pass the official quiz before starting practice."}, 403)
                return
            self.send_json(public_state(practice_state(), practice=True))
        elif path == "/status":
            self.send_json({
                "quizId": QUIZ["id"],
                "attempts": STATE["attempts"],
                **official_progress(),
            })
        elif path.startswith("/assets/"):
            asset = (ASSET_ROOT / unquote(path.removeprefix("/assets/"))).resolve()
            if (not asset.is_relative_to(ASSET_ROOT.resolve()) or not asset.is_file()
                    or asset.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}):
                self.send_error(404)
                return
            data = asset.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(asset.name)[0])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_error(404)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in {"/submit", "/practice-submit"}:
            self.send_error(404)
            return
        origin = self.headers.get("Origin")
        if origin and origin not in {f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"}:
            self.send_json({"error": "This quiz only accepts its own browser page."}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 8192:
                raise ValueError("Invalid request size")
            submission = json.loads(self.rfile.read(length))
            if not isinstance(submission, dict):
                raise ValueError("An answer is required")
        except (ValueError, json.JSONDecodeError):
            self.send_json({"error": "Submit one answer for this question."}, 400)
            return

        with STATE_LOCK:
            practice = path == "/practice-submit"
            if practice and not STATE["completed"]:
                self.send_json({"error": "Pass the official quiz before starting practice."}, 403)
                return
            self.check_answer(submission, practice)

    def check_answer(self, submission, practice):
        state = practice_state() if practice else STATE
        question = next((q for q in QUIZ["questions"] if q["id"] == submission.get("questionId")), None)
        if question is None:
            self.send_json({"error": "Unknown quiz question."}, 400)
            return
        variant_index = state["variantIndices"].get(question["id"], 0)
        submitted_index = submission.get("revision")
        if (type(submitted_index) is not int or submitted_index != variant_index
                or question["id"] in state["passedConcepts"]):
            self.send_json({"error": "This question has changed or was already passed. Reload the page."}, 409)
            return
        variant = question["variants"][variant_index % len(question["variants"])]
        selected = submission.get("answer")
        if type(selected) is not int or not 0 <= selected < len(variant["choices"]):
            self.send_json({"error": "Choose one of this question's answers."}, 400)
            return
        correct = selected == variant["answer"]
        if not practice:
            if correct:
                state["passedConcepts"].append(question["id"])
            else:
                state["variantIndices"][question["id"]] = variant_index + 1
            state["attempts"] += 1
            state["completed"] = len(state["passedConcepts"]) == len(QUIZ["questions"])
            save_state()
            record_github_pass()
        self.send_json({
            "feedback": {
                "correct": correct,
                "correctChoice": variant["choices"][variant["answer"]],
                "explanation": variant.get("explanation", question["flashcard"]["back"]),
                "flashcard": None if correct else question["flashcard"],
            },
            "progress": None if practice else official_progress(),
        })


def create_server(port=None):
    """Bind the first available quiz port, or the exact requested override."""
    if port is not None:
        return ThreadingHTTPServer(("127.0.0.1", port), Handler)
    for candidate in range(18400, 18500):
        try:
            return ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
    raise OSError(errno.EADDRINUSE, "Quiz ports 18400–18499 are busy; choose a free port with --port")


def launch_detached(args):
    """Start outside the launcher's lifetime and verify the recorded quiz is reachable."""
    info_path = args.quiz.resolve().with_name("server.json")
    command = [sys.executable, "-B", str(Path(__file__).resolve()), *[value for value in sys.argv[1:] if value != "--detach"]]
    if info_path.exists():
        info = json.loads(info_path.read_text())
        if info["quizId"] != QUIZ["id"]:
            raise ValueError("Server metadata belongs to another quiz; use a unique task directory")
        origin = f"http://127.0.0.1:{int(info['port'])}"
        try:
            with urlopen(origin + "/status", timeout=1) as response:
                running = json.load(response)
        except OSError:
            running = None
        if running and running.get("quizId") == QUIZ["id"]:
            raise ValueError(f"Quiz already running at {info['url']} (PID {info['pid']}); reuse it or stop that quiz before restarting")
        if args.port is None:
            command.extend(["--port", str(info["port"])])

    log_path = info_path.with_name("server.log")
    options = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with log_path.open("ab") as log:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **options)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Quiz failed to start; see {log_path}")
        try:
            info = json.loads(info_path.read_text())
            if info["pid"] == process.pid:
                with urlopen(f"http://127.0.0.1:{info['port']}/status", timeout=1) as response:
                    if json.load(response)["quizId"] == QUIZ["id"]:
                        print(f"Quiz ready at {info['url']} (PID {process.pid}; log: {log_path})", flush=True)
                        return
        except (OSError, json.JSONDecodeError):
            pass  # The child has not yet published readiness; retry within the startup deadline.
        time.sleep(.05)
    process.terminate()
    process.wait(timeout=5)
    raise RuntimeError(f"Quiz startup timed out; see {log_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quiz", required=True, type=Path, help="Task-specific quiz JSON path")
    parser.add_argument("--port", type=int, help="Use this port instead of the first free port in 18400–18499")
    parser.add_argument("--credit", action="append", default=[], help="Already passed concept id; repeat as needed")
    parser.add_argument("--pr", help="Authorized PR URL: record a GitHub pass after official completion")
    parser.add_argument("--revalidate", action="store_true", help="Confirm a reviewed PR tweak leaves every quiz concept unchanged")
    parser.add_argument("--detach", action="store_true", help="Keep the quiz running after the launching chat or shell finishes")
    args = parser.parse_args()
    if args.revalidate and not args.pr:
        parser.error("--revalidate requires --pr")

    QUIZ = load_quiz(args.quiz)
    if args.detach:
        try:
            launch_detached(args)
        except (OSError, ValueError, RuntimeError) as error:
            parser.error(str(error))
        sys.exit(0)
    RESULT_PATH = args.quiz.with_name("result.json")
    ASSET_ROOT = args.quiz.resolve().parent / "assets"
    STATE = initial_state(args.credit)
    if args.pr:
        bind_pr(QUIZ, STATE, resolve_pr(args.pr), revalidate=args.revalidate)
        GITHUB_GATE = {"state": "waiting"}
    save_state()
    try:
        server = create_server(args.port)
    except OSError as error:
        parser.error(str(error))
    PORT = server.server_port
    write_json_atomic(args.quiz.resolve().with_name("server.json"), {
        "quizId": QUIZ["id"], "quizPath": str(args.quiz.resolve()), "pid": os.getpid(),
        "port": PORT, "url": f"http://localhost:{PORT}/",
    })
    record_github_pass()
    print(f"Quiz ready at http://localhost:{PORT}/", flush=True)
    server.serve_forever()
