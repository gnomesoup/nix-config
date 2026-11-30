import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdir, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { createOrchestrator, projectSettings } from './core.mjs';

const git = (cwd, ...args) => execFileSync('git', args, { cwd, stdio: 'pipe' });

test('project toggle persists across sessions and shares settings only with linked worktrees', async () => {
  const root = await mkdtemp(join(tmpdir(), 'orchestrate-'));
  try {
    const [a, b, worktree, state] = ['a', 'b', 'linked', 'state'].map((p) => join(root, p));
    await Promise.all([mkdir(a), mkdir(b)]);
    git(a, 'init', '-q');
    git(a, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'base', '--allow-empty');
    git(a, 'worktree', 'add', '-q', '--detach', worktree);
    git(b, 'init', '-q');
    const settings = projectSettings(state, a);
    assert.deepEqual(await settings.read(), { enabled: false });
    await settings.update({ enabled: true, model: 'example/light' });
    assert.deepEqual(await projectSettings(state, worktree).read(), { enabled: true, model: 'example/light' });
    assert.deepEqual(await projectSettings(state, b).read(), { enabled: false });
    await Promise.all([
      projectSettings(state, worktree).update({ enabled: false }),
      settings.update({ model: 'example/lighter' }),
    ]);
    assert.deepEqual(await settings.read(), { enabled: false, model: 'example/lighter' });
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

function fixture({ failure, focused = false, keep = false, replacement = false, takenOver = false, focusDuringCleanup = false, readFailure = false, paneStatus = 'done' } = {}) {
  const calls = [];
  const pane = { pane_id: 'w1:p2', terminal_id: 'worker-terminal' };
  let name;
  let removed = false;
  let prompt;
  let processReads = 0;
  const missing = () => Object.assign(new Error('not found'), { code: 'pane_not_found' });
  const runner = createOrchestrator(async (args) => {
    calls.push(args);
    const [group, verb, target] = args;
    if (group === 'pane' && verb === 'layout') return { layout: { panes: [{ pane_id: 'w1:p1', rect: { width: 160, height: 35 } }] } };
    if (group === 'pane' && verb === 'split') return { pane };
    if (group === 'agent' && verb === 'start') {
      name = target;
      return { agent: { ...pane, name, agent: 'pi', interactive_ready: true } };
    }
    if (group === 'agent' && verb === 'prompt') {
      prompt = args[3];
      if (failure) throw new Error(failure);
      return {};
    }
    if (group === 'agent' && verb === 'get') return { agent: {
      ...pane, name, agent: 'pi', agent_status: failure === 'busy' ? 'working' : 'done', interactive_ready: true,
    } };
    if (group === 'agent' && verb === 'read') {
      if (readFailure) throw new Error('read failed');
      const [begin, end] = prompt.match(/HERDR_(?:BEGIN|END)_[a-f0-9]+/g);
      return `${prompt}\n${begin}\nobserved evidence\n${end}\ntrailing UI`;
    }
    if (group === 'pane' && verb === 'process-info') {
      const pid = ++processReads > 1 && takenOver ? 30 : 20;
      return { process_info: { pane_id: pane.pane_id, shell_pid: 10, foreground_process_group_id: pid, foreground_processes: [{ pid }] } };
    }
    if (group === 'pane' && verb === 'get' && target === pane.pane_id) {
      if (removed) throw missing();
      return { pane: { ...pane, agent: 'pi', agent_status: paneStatus, terminal_id: replacement ? 'other' : pane.terminal_id, focused: focused || (focusDuringCleanup && processReads > 1) } };
    }
    if (group === 'pane' && verb === 'close' && target === pane.pane_id) {
      removed = true;
      return {};
    }
    assert.fail(`Unexpected command: ${args.join(' ')}`);
  });
  return { calls, runner, go: () => runner.run({ parent: 'w1:p1', cwd: '/project', task: 'Review diff', model: { provider: 'example', id: 'light' }, keep }) };
}

test('captures only the current worker report, then verifies pane removal', async () => {
  const { calls, go } = fixture();
  assert.deepEqual(await go(), { ok: true, text: 'observed evidence', pane: 'w1:p2', cleanup: 'closed' });
  const start = calls.find((a) => a[1] === 'start');
  assert.deepEqual(start.slice(start.indexOf('--provider')), ['--provider', 'example', '--model', 'light']);
  assert.ok(start.includes('ask_questions,herdr_worker'));
  const steps = calls.map((a) => a.slice(0, 2).join(' '));
  assert.ok(steps.includes('agent read') && steps.indexOf('agent read') < steps.indexOf('pane close'));
  assert.equal(steps.at(-1), 'pane get');
});

test('a settled prompt failure still cleans up the worker', async () => {
  const { go } = fixture({ failure: 'prompt failed' });
  assert.deepEqual(await go(), { ok: false, text: 'prompt failed', pane: 'w1:p2', cleanup: 'closed' });
});

test('busy, focused, replaced, repurposed, and explicitly kept panes are never closed', async () => {
  for (const options of [{ failure: 'busy' }, { focused: true }, { replacement: true }, { takenOver: true }, { keep: true }]) {
    const { calls, go } = fixture(options);
    assert.notEqual((await go()).cleanup, 'closed');
    assert.equal(calls.some((a) => a[1] === 'close'), false);
  }
});

test('checks focus again after inspecting the worker process', async () => {
  const { calls, go } = fixture({ focusDuringCleanup: true });
  assert.match((await go()).cleanup, /focused/);
  assert.equal(calls.some((a) => a[1] === 'close'), false);
});

test('preserves unread results even when cleanup is retried', async () => {
  const { calls, go, runner } = fixture({ readFailure: true });
  assert.match((await go()).cleanup, /uncollected/);
  await runner.cleanPending();
  assert.equal(calls.some((a) => a[1] === 'close'), false);
});

test('the final pane snapshot must be settled even if agent get reported done', async () => {
  for (const status of ['working', 'blocked', 'unknown']) {
    const { calls, go } = fixture({ paneStatus: status });
    assert.match((await go()).cleanup, /left open/);
    assert.equal(calls.some((a) => a[1] === 'close'), false);
  }
});
