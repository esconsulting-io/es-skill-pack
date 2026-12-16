// Exercise the actual bundled GitHub script without contacting GitHub.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const workflow = fs.readFileSync(path.join(__dirname,
  '../skills/pr-comprehension-quiz/assets/quiz-gate.yml'), 'utf8');
const script = workflow.split('          script: |\n')[1]
  .split('\n').map(line => line.startsWith('            ') ? line.slice(12) : line).join('\n');
const run = new AsyncFunction('github', 'context', 'core', script);

async function check({ statuses = {}, draft = false, moved = false, event = 'ready_for_review' } = {}) {
  const pr = { number: 7, state: 'open', draft, head: { sha: 'current' }, node_id: 'PR_7' };
  let reads = 0;
  const outcome = { conversions: 0, failures: [] };
  const github = {
    rest: {
      pulls: { get: async () => ({ data: ++reads > 1 && moved ? { ...pr, head: { sha: 'newer' } } : pr }) },
      repos: { listCommitStatusesForRef() {} },
    },
    paginate: { iterator: async function* (_, options) { yield { data: statuses[options.ref] || [] }; } },
    graphql: async (_, variables) => {
      assert.equal(variables.id, 'PR_7');
      outcome.conversions += 1;
    },
  };
  const context = { repo: { owner: 'example', repo: 'app' }, payload: event === 'status'
    ? { context: 'quiz-passed/pr-7' } : { pull_request: { number: 7 } } };
  await run(github, context, { info() {}, setFailed: message => outcome.failures.push(message) });
  return outcome;
}

(async () => {
  assert.equal((await check()).conversions, 1, 'Missing proof must return a ready PR to draft');
  assert.equal((await check({ draft: true })).conversions, 0, 'A draft stays a draft');
  const passed = { current: [{ context: 'quiz-passed/pr-7', state: 'success' }] };
  assert.deepEqual(await check({ statuses: passed }), { conversions: 0, failures: [] });
  assert.deepEqual(await check({ statuses: passed, event: 'status' }), { conversions: 0, failures: [] });
  assert.equal((await check({ statuses: { previous: passed.current } })).conversions, 1,
    'A previous commit pass cannot satisfy this commit');
  assert.equal((await check({ statuses: { current: [{ context: 'quiz-passed/pr-8', state: 'success' }] } })).conversions, 1,
    'Another PR pass cannot satisfy this PR');
  assert.equal((await check({ statuses: { current: [
    { context: 'quiz-passed/pr-7', state: 'failure' },
    { context: 'quiz-passed/pr-7', state: 'success' },
  ] } })).conversions, 1, 'The newest status wins');
  assert.equal((await check({ moved: true })).conversions, 0, 'A stale workflow cannot change a newer PR commit');
  console.log('GitHub workflow checks passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
