# Browser quiz runner

All paths below resolve from the installed `skills/pr-comprehension-quiz/` directory. Use its actual location; do not assume a publisher's home directory or a particular plugin cache layout.

## JSON contract

Copy `assets/quiz.example.json` to a new task directory as `quiz.json` and replace the example values:

- `id`: unique task, stage, and revision identifier.
- `title` and `description`: explain what the developer is reviewing.
- `referenceUrl` and `referenceLabel`: the reviewable plan or draft PR. Omit both only when deliberately running a standalone demonstration.
- Optional `glossary`: an array of `{ "term": "source of truth", "definition": "The authoritative record." }` entries. Whole terms are highlighted in descriptions, prompts, feedback, and learning aids. Definitions appear on hover, focus, or tap; Escape dismisses them. Choices support inline code without glossary buttons.
- `questions`: concept records, each with a stable unique `id`, `flashcard: {front, back}`, and at least two `variants`.
- Each variant has a `prompt`, at least two `choices`, a zero-based integer `answer` index, and an optional `explanation`. Initial and retry questions must test the same concept in materially different ways. If an explanation is omitted, the flashcard's back supplies it.

Use single backticks for inline code in authored text, including answer choices. For example, a JSON prompt may contain ``"Why use `accountName.keyword`?"``. The renderer creates literal `<code>` nodes; it never executes authored HTML or adds glossary buttons inside code. Unclosed, multiline, and multiple-backtick spans remain plain text. This formatter does not provide full Markdown.

Unanswered questions never include answer keys, explanations, or flashcards in their browser payload. After checking one answer, the server returns that question's correct choice and explanation. A miss also returns its flashcard. Optional learning aids are visible on the question before answering or on the flashcard after a miss.

Use `aids` arrays on variants or flashcards, containing:

```json
[
  { "type": "example", "title": "Before and after", "text": "A concrete scenario." },
  { "type": "steps", "title": "Flow", "steps": ["Choose an answer", "Read feedback", "Apply the concept"] },
  { "type": "image", "src": "assets/diagram.svg", "alt": "Describe the meaningful content.", "caption": "Explain what to notice." }
]
```

Keep definitions and pre-answer aids neutral; put answer-revealing illustrations on flashcards. Images must be local PNG, JPEG, GIF, WebP, or SVG files under `assets/` beside the task's `quiz.json`. Remote images and HTML aids are unsupported. The server rejects traversal and symlinks that escape that folder, and serves SVG with a sandbox policy. The runnable example references `assets/concept-credit.svg`; copy `assets/illustrations/` from the skill as the task's `assets/` folder when trying it unchanged.

## Launch

The runner uses Python 3 and its standard library. No package installation, API key, account connection, or hosted server is needed. Omit `--port` to bind the first free port in **18400–18499**, separate from the usual app development ports:

```bash
quiz_skill_dir="/absolute/path/to/installed/skills/pr-comprehension-quiz"
quiz_task_dir="$HOME/.local/state/pr-comprehension-quiz/my-task-final"
mkdir -p "$quiz_task_dir"
cp "$quiz_skill_dir/assets/quiz.example.json" "$quiz_task_dir/quiz.json"
cp -R "$quiz_skill_dir/assets/illustrations" "$quiz_task_dir/assets"
# Author the task-specific questions before launching.
python3 "$quiz_skill_dir/scripts/server.py" \
  --quiz "$quiz_task_dir/quiz.json" --detach
```

`--detach` starts outside the launching chat or shell's process group and verifies the quiz's `/status` before reporting readiness. Share its printed URL. `server.json` and `server.log` live beside `quiz.json`; they retain the quiz identity, process ID, port, URL, and diagnostics. Restarts reuse that port unless explicitly overridden. An already-running quiz is reported clearly; reuse it, or verify its PID and quiz path before stopping only that process for an intentional restart. Never run two servers against one result file. Foreground mode remains available by omitting `--detach` for tests or an existing service supervisor.

The running server freezes its HTML in memory, keeping its page paired with its API even when skills are updated or removed. No shared skill-file update is needed to keep an existing quiz usable. Detached processes survive launcher exit, but not an OS restart; relaunch the saved quiz afterward to resume at the recorded URL with its saved credit.

Binding reserves the selected port immediately, so concurrent quizzes choose different ports. Use `--port 18403` when an exact port is needed. An occupied explicit port or a full default range fails clearly without falling back to app ports. Never stop an unrelated process to free a port. The browser must reach the same host's loopback service through ordinary localhost resolution or supported port forwarding. This package does not provide remote hosting or a cloud-to-user tunnel.

## Saved credit

`result.json` lives beside the task's `quiz.json`. It contains `quizId`, a digest of the questions, `attempts`, `passedConcepts`, `variantIndices`, and `completed`. Each official answer check counts as one attempt. Writes use an atomic temporary-file replacement. Restarting the same quiz resumes its saved progress.

For a concept passed in an earlier stage, add `--credit concept-id` when **first** starting a new quiz. Repeat the option for multiple concepts. Verify the prior saved pass and compare the concept's meaning before granting credit. The runner rejects unknown concepts and rejects `--credit` if progress already exists; restart without that option.

If questions change after progress exists, the runner rejects the changed digest. Use a new quiz ID and directory; carry forward only verified, unchanged concept credit. Do not edit a progress file to manufacture a pass.

`GET /status` reports `quizId`, `attempts`, `passed`, `total`, and `completed`. The official gate passes only when `completed` is true, `passed` equals `total`, and the saved `passedConcepts` covers every applicable concept. Check the quiz ID matches the current gate.

Optional `--pr <URL>` records the complete official result as a PR-specific GitHub commit status. Saved `githubPr` metadata binds the quiz to its PR and commit; `githubGate` in browser responses and `/status` reports recording progress. See [GitHub gate instructions](github-gate.md) for enforcement and carrying unchanged credit to a new commit with `--revalidate`.

## Retries and practice

Each answer selection automatically sends one submission to `/submit` with `questionId`, the public question's integer `revision`, and a zero-based integer `answer`. Correct concepts retain credit immediately; missed concepts advance to the next revision and show their explanations and flashcards inline. Reloading loads the next variant for a missed concept. Stale or already-passed submissions are rejected without changing progress. With two variants, repeated misses alternate between them; add more variants when a concept needs more distinct attempts.

After the official pass, **Take again for practice** opens `/practice`. Every attempt tests every concept with the next variant, gives immediate feedback per answer, and gets a separate browser score. After answering all questions, the page offers another full retake, with inline flashcards for misses. **View saved pass** returns to the official completion screen. Practice is available only after official completion, resets on reload, and never changes official progress or attempt count.

The server handles concurrent browser connections; official progress changes are serialized. One server instance owns one task directory. Do not launch two processes against the same `result.json`.
