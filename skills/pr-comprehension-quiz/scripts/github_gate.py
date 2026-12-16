"""Record verified quiz credit as a GitHub status on one PR's exact commit."""

from hashlib import sha256
import json
import re
import subprocess


def gh(*arguments, body=None):
    """Use the existing gh login without exposing credentials or shell expansion."""
    result = subprocess.run(
        ["gh", *arguments], input=json.dumps(body) if body is not None else None,
        capture_output=True, text=True, timeout=20,
    )
    if result.returncode:
        raise RuntimeError("GitHub request failed. Check gh login and access to the PR.")
    return json.loads(result.stdout)


def resolve_pr(url):
    match = re.fullmatch(r"https://([\w.-]+)/([\w.-]+)/([\w.-]+)/pull/([1-9]\d*)/?", url)
    if not match:
        raise ValueError("Use the full HTTPS GitHub PR URL, without query parameters.")
    host, owner, repository, number = match.groups()
    current = gh("pr", "view", url, "--json", "state,headRefOid")
    if current["state"] != "OPEN":
        raise ValueError("The quiz gate needs an open PR.")
    return {
        "url": url.rstrip("/"), "host": host, "repo": owner + "/" + repository,
        "number": int(number), "sha": current["headRefOid"],
    }


def bind_pr(quiz, state, binding, revalidate=False):
    """Require explicit revalidation to carry a saved quiz to a changed PR commit."""
    if quiz.get("referenceUrl", "").rstrip("/") != binding["url"]:
        raise ValueError("The quiz referenceUrl must point to the PR being verified.")
    previous = state.get("githubPr")
    if previous and previous["url"] != binding["url"]:
        raise ValueError("This quiz belongs to another PR. Create a separate quiz.")
    if previous and previous["sha"] != binding["sha"] and not revalidate:
        raise ValueError("The PR changed. Review the diff, then use --revalidate only for unchanged concepts.")
    state["githubPr"] = binding


def publish_pass(quiz, state):
    """Publish only complete, current quiz evidence; practice cannot call this path."""
    expected = {question["id"] for question in quiz["questions"]}
    passed = state.get("passedConcepts", [])
    digest = sha256(json.dumps(quiz["questions"], sort_keys=True).encode()).hexdigest()
    if (state.get("completed") is not True or set(passed) != expected
            or len(passed) != len(expected) or state.get("quizId") != quiz["id"]
            or state.get("quizDigest") != digest):
        raise ValueError("Every current quiz concept must have verified saved credit.")
    binding = state["githubPr"]
    current = resolve_pr(binding["url"])
    if current["sha"] != binding["sha"]:
        raise ValueError("The PR changed during the quiz. Review and revalidate before recording a pass.")
    # ponytail: local evidence is trusted; this deters casual bypass, not local tampering.
    gh(
        "api", "--hostname", binding["host"],
        "repos/" + binding["repo"] + "/statuses/" + binding["sha"],
        "--method", "POST", "--input", "-",
        body={
            "state": "success", "context": "quiz-passed/pr-" + str(binding["number"]),
            "description": "All " + str(len(expected)) + " quiz concepts passed.",
        },
    )
