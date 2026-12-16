# ES Skill Pack

Reusable coding-agent skills from ES Consulting. This repository is private while the pack is prepared for a future public release.

## Skills

| Skill | Purpose |
| --- | --- |
| [PR comprehension quiz](skills/pr-comprehension-quiz/SKILL.md) | Check understanding of a plan or PR in a local browser, with immediate feedback, flashcards, saved credit, and focused retries. |

## Install

With access to this private repository, clone it:

```bash
git clone https://github.com/esconsulting-io/es-skill-pack.git
```

For Codex, register the local marketplace:

```bash
codex plugin marketplace add /absolute/path/to/es-skill-pack
```

Then install **ES Skill Pack** from the plugin directory. For Claude Code:

```text
/plugin marketplace add /absolute/path/to/es-skill-pack
/plugin install es-skill-pack@es-skill-pack-marketplace
```

For another agent that supports skills, install the complete `skills/pr-comprehension-quiz/` folder, including its scripts, assets, and references, using that agent's installation convention.

## Use the quiz

Ask your coding agent:

> Use the PR comprehension quiz for this pull request.

The runner requires Python 3.9+ and a browser that can reach its localhost URL. It uses the Python standard library and needs no package installation or API keys for standalone quizzes. GitHub pass markers are optional and use an existing `gh` login.

See the [runner reference](skills/pr-comprehension-quiz/references/browser-quiz.md) for quiz authoring, launch commands, saved credit, and practice. Installing this pack does not require quizzes in a repository. Enable a repository gate only when requested, using the bundled [repository instructions](skills/pr-comprehension-quiz/assets/repository-instructions.md) and [GitHub gate guide](skills/pr-comprehension-quiz/references/github-gate.md).

## Development

No dependency installation is required for the Python and workflow checks:

```bash
python3 -m unittest discover -s tests -v
node tests/test_workflow.cjs
```

The optional browser regression uses an existing Playwright installation and a disposable quiz:

```bash
QUIZ_TEST_BROWSER_MODULE=/absolute/path/to/playwright node tests/test_browser.cjs
```

Keep task quizzes, saved results, credentials, and customer examples outside this repository.

## Attribution and license

The PR comprehension quiz is imported from **PR Comprehension Quiz v1.2.3**, authored by Shane Zarechian. Its skill, runner, browser UI, references, example assets, and tests are preserved unchanged. Only pack-level packaging and documentation are adapted for ES Skill Pack.

MIT licensed; the original copyright notice is preserved in [LICENSE](LICENSE).
