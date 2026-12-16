# Lightweight GitHub gate

The runner can publish a native GitHub commit status named `quiz-passed/pr-<number>`. It checks the quiz ID, question digest, and saved credit for every concept, then verifies the PR still has the commit captured when the quiz started. A pass for another PR or an older commit does not satisfy the guard.

This deters casual bypass. A person with control of local evidence or repository write access can still manufacture a pass. It does not prove who answered.

## Enable enforcement

In a repository the user has authorized, copy `assets/quiz-gate.yml` from the installed skill into `.github/workflows/quiz-gate.yml` and follow that repository's normal commit and PR process. The guard becomes active after the workflow reaches the default branch.

The workflow checks the current PR commit when a PR opens, is marked ready, or receives another commit. If proof is missing, it returns a ready PR to draft. It also recognizes recorded pass statuses. The workflow runs trusted base-branch code without checking out or executing PR code, and requires only read access to statuses plus write access to pull requests. Its GitHub action is pinned.

This is an asynchronous draft guard. It can briefly leave a PR ready while the workflow runs; it does not install branch protection or a required merge check. It does not automatically mark a passing draft ready, merge, deploy, or request reviews.

## Run a final quiz

Use the existing authenticated `gh` CLI with access to the target PR and permission to write commit statuses. Set the quiz's `referenceUrl` to that PR's full HTTPS URL. Launch:

```bash
python3 "$quiz_skill_dir/scripts/server.py" \
  --quiz "$quiz_task_dir/quiz.json" \
  --pr https://github.com/OWNER/REPO/pull/NUMBER
```

`--pr` opts into the external write and pins the current commit. A plan quiz or standalone demonstration omits it. The server records proof in the background only after official completion; practice never publishes proof. The completion screen and `/status` expose whether recording is pending, passed, or failed. Failures preserve saved quiz credit. Restart the same server to retry recording after resolving access or network errors.

## Small PR tweaks

Inspect the change before carrying credit forward. When no concept changed, stop the task's previous runner and restart it with the same quiz directory and `--pr <URL> --revalidate`. This updates the commit binding and republishes the verified pass without resetting credit or requiring another answer. Do not run two servers against the same result file.

If some concepts changed, make a new quiz ID and directory with questions covering the current PR. Verify prior credit and compare each concept's meaning, then use `--credit` only for unchanged concepts. The user answers only the remaining new or changed concepts. All other readiness checks still apply.
