---
name: pr-comprehension-quiz
description: Run a local browser comprehension quiz for a technical plan or pull request, with immediate answer feedback, keyword definitions, learning aids, a 100% pass gate, saved concept credit, flashcards, alternate retries, and practice retakes. Use for a pre-PR quiz, plan comprehension check, enabling this gate in a repository, or when repository instructions require it.
license: MIT
---

# PR comprehension quiz

Help the developer understand the actual change before advancing its review gate. Use the bundled browser template and Python runner; keep all remaining questions on one page.

## Enable a repository gate when requested

If the user asks to require this flow for the repository, read its current agent instructions and add the snippet in [assets/repository-instructions.md](assets/repository-instructions.md) to the appropriate existing instructions file. Use `AGENTS.md` when there is no established equivalent. Preserve surrounding instructions and reconcile an existing comprehension gate rather than adding a duplicate. Follow the repository's branch and worktree rules for the edit. Installation alone does not authorize a policy change.

## Choose the stage

- **Plan:** Only when the project's existing planning process requires a Technical Plan. Link the reviewable plan and quiz intended behavior, decisions, constraints, and risks before coding. A pass does not replace required engineering approval. Do not create a plan just to add a quiz.
- **Final:** After implementation, self-review, and required validation, or after documenting a QA blocker that warrants a draft. Create or reuse an authorized draft PR with a description explaining the finished change. Quiz actual behavior, reasoning, risks, verification, and material differences from the plan. Work that skips a plan gets this one quiz.

Respect the current request and repository's permissions. The quiz does not authorize creating a PR, marking it ready, merging, deploying, or writing to external services by itself. If a required plan or draft PR is unavailable, report what is missing and keep the gate pending.

## Author the quiz

Read [references/browser-quiz.md](references/browser-quiz.md) for the JSON contract, launch command, saved results, and retry mechanics. Start from [assets/quiz.example.json](assets/quiz.example.json). Reuse [assets/index.html](assets/index.html) without recreating the UI.

Ask **3–5 concepts for small PRs, 6–8 for routine PRs, or 9–16 for broad or high-impact PRs**, counted across the plan and final stages. Choose by impact and breadth. Cover observable behavior, the reason for the implementation, material constraints or risks, actual verification and its limits, and anything that changed from the plan. Avoid trivia, filler, answer-position tricks, and unsupported claims about tests or runtime behavior.

Give each concept a stable ID, a focused flashcard, and at least two materially different question variants testing the same idea. Each variant has one correct answer. Do not reveal correct choices in chat before the developer answers.

Add a short `explanation` to each variant so checking an answer explains why it is correct.

Use single backticks around code identifiers, expressions, and short query patterns in quiz prose and answer choices. The template renders them as safe inline code in prompts, choices, explanations, flashcards, and text aids. Inline code stays literal; glossary definitions apply to surrounding prose, and choices never contain nested definition controls.

Review every question variant's prompt and answer choices for unfamiliar terms needed to interpret them. Prioritize those terms, including identifiers, acronyms, and implementation phrases, over broader background vocabulary when choosing the quiz-level `glossary`. Use the wording that appears in the quiz, with concise, neutral definitions that explain meaning without revealing the correct answer. Before publishing, check that the glossary covers the terms needed to understand each question.

Add text examples, step diagrams, or local images in `aids` only when they clarify the concept. Question aids are visible before answering; put answer-revealing aids on the flashcard. Copy required illustrations into the task's `assets/` directory and provide descriptive image alt text. The bundled example includes an illustration in `assets/illustrations/`.

Keep each task's `quiz.json` and `result.json` outside product repositories and outside the installed plugin. Use a unique quiz ID and directory for each stage or revision. Credit only exact concepts already answered correctly whose meaning has not changed; verify their saved passing result before using `--credit`. An unchanged concept keeps credit even if a later attempt misses another concept.

## Run and verify

1. Locate this installed skill's directory from the actual `SKILL.md` path. Check Python 3 is available; the runner needs only the standard library.
2. Start `scripts/server.py --detach --quiz <task quiz path>`; it verifies readiness and leaves a process running after the chat or launching shell exits. The first launch automatically binds a free port in **18400–18499**; restarts reuse the port recorded in the task's `server.json`. Share the printed URL and keep the server running. `server.json` records the quiz path, URL, and PID; `server.log` records startup and request errors. If the quiz is already running, reuse its URL. Before an intentional restart, verify the recorded PID belongs to this exact quiz and stop only that process; saved credit survives. Use `--port` only when an exact port is needed, and never stop an unrelated process to free it. Quote absolute paths. The runner binds to `127.0.0.1` and snapshots its HTML at startup so later skill updates cannot mix a new page with an old API. An OS restart still requires relaunching the saved quiz.
3. Verify the full URL from the user's browser host and open it with available browser tools. A server-only HTTP check is insufficient if the agent and user run on different hosts. If no browser connection or localhost forwarding is available, report the browser check as unverified and keep the gate pending.
4. Share the full localhost quiz URL and its reviewable plan or draft PR link. The user answers the quiz. Automated test submissions belong in separate disposable test quizzes and never count as the user's pass.
5. After submission, read `/status` and the task's saved `result.json`. Require `completed: true`, `passed == total`, and credit for every applicable concept in `passedConcepts`. A visit, an unanswered question, silence, a practice score, or an agent-submitted test is not a pass.

Selecting an answer automatically checks that question and shows immediate feedback. Correct concept credit is saved immediately. Misses show explanations and focused flashcards inline; after answering the visible questions, retry only missed concepts with alternate questions. Keep all remaining questions on one page and credit for correct concepts. Do not substitute chat popups or a one-question-at-a-time flow. Restart the same server without `--credit` if necessary; saved progress survives.

## Advance the gate

For repositories using the lightweight GitHub guard, read [the GitHub gate instructions](references/github-gate.md). Run final quizzes with `--pr <PR URL>` so the server records a PR-specific commit status only after verified official completion. Install the bundled workflow only in repositories authorized by the user; without it, the pass record alone cannot undo a manual Ready for review click.

Keep the PR a draft until the user has a verified 100% result and all other readiness requirements are satisfied. When readiness changes are authorized, advance only after those checks. If the change materially evolves, make a new quiz and credit only unchanged concepts before marking it ready.

After a small tweak, inspect the diff. If every quiz concept remains unchanged, restart the same quiz with `--pr <PR URL> --revalidate` to carry its verified credit to the current commit. Do not make the user retake unchanged concepts. If concepts changed, author a new quiz and carry forward only verified unchanged credit with `--credit`. Never use `--revalidate` to waive changed behavior, reasoning, risks, or verification.

Leave unfinished quizzes running and report the pending gate; never infer a pass during unattended work. Once complete, keep the server available if the user wants practice; stop it when the user is finished. Practice retakes test every concept with a separate temporary score and never change the official pass.
