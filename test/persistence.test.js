const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createFileStorage } = require('../storage');
const { createState } = require('../state');
const { createRaft } = require('../raft');
const { createClient } = require('../client');
const { startCluster, getFreePorts } = require('./helpers/cluster');

const ROOT = path.resolve(__dirname, '..');

function makeTempDir(t, prefix = 'raft-kv-persist-') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 }));
  return dir;
}

function makeClient(cluster, leaderId = null) {
  return createClient({
    config: cluster.config,
    leaderId,
    timeoutMs: 9000,
    attemptTimeoutMs: 1000,
  });
}

function voteRequest(term, candidateId) {
  return { term, candidateId, lastLogIndex: 0, lastLogTerm: 0 };
}

test('a granted vote and term survive restart and prevent a second vote in the same term', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(dir);

  let state = createState(storage.load());
  let raft = createRaft(1, state, { storage });

  assert.deepEqual(
    raft.handleRequestVote(voteRequest(1, 2)),
    { term: 1, voteGranted: true },
  );
  raft.stop();

  let saved = storage.load();
  assert.equal(saved.currentTerm, 1);
  assert.equal(saved.votedFor, 2);

  // Simulate a crash/restart in the same term.
  state = createState(saved);
  raft = createRaft(1, state, { storage });

  assert.deepEqual(
    raft.handleRequestVote(voteRequest(1, 3)),
    { term: 1, voteGranted: false },
  );
  assert.deepEqual(
    raft.handleRequestVote(voteRequest(1, 2)),
    { term: 1, voteGranted: true },
  );

  // A higher term clears the vote durably and may be granted to a new candidate.
  assert.deepEqual(
    raft.handleRequestVote(voteRequest(2, 3)),
    { term: 2, voteGranted: true },
  );
  raft.stop();

  saved = storage.load();
  assert.equal(saved.currentTerm, 2);
  assert.equal(saved.votedFor, 3);

  state = createState(saved);
  raft = createRaft(1, state, { storage });
  assert.deepEqual(
    raft.handleRequestVote(voteRequest(2, 2)),
    { term: 2, voteGranted: false },
  );
  assert.deepEqual(
    raft.handleRequestVote(voteRequest(2, 3)),
    { term: 2, voteGranted: true },
  );
  assert.deepEqual(
    raft.handleRequestVote(voteRequest(3, 1)),
    { term: 3, voteGranted: true },
  );
  raft.stop();

  saved = storage.load();
  assert.equal(saved.currentTerm, 3);
  assert.equal(saved.votedFor, 1);
});

test('AppendEntries entries are persisted before replying and conflicts are persisted on truncation', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(dir);

  const entries = [
    { term: 1, command: { op: 'noop' } },
    { term: 1, command: { op: 'set', key: 'k', value: 41, requestId: 'r1' } },
  ];

  let state = createState(storage.load());
  let raft = createRaft(1, state, { storage });

  const reply = raft.handleAppendEntries({
    term: 1,
    leaderId: 2,
    prevLogIndex: 0,
    prevLogTerm: 0,
    entries,
    leaderCommit: 0,
  });
  assert.deepEqual(reply, { term: 1, success: true });
  raft.stop();

  // Read the file immediately after the reply path; the entries must already be there.
  let saved = storage.load();
  assert.equal(saved.currentTerm, 1);
  assert.equal(saved.votedFor, null);
  assert.deepEqual(saved.log, [
    { term: 0, command: null },
    { term: 1, command: { op: 'noop' } },
    { term: 1, command: { op: 'set', key: 'k', value: 41, requestId: 'r1' } },
  ]);

  // Restart and accept a new leader whose entry conflicts at index 1.
  state = createState(saved);
  raft = createRaft(1, state, { storage });
  const conflictReply = raft.handleAppendEntries({
    term: 3,
    leaderId: 3,
    prevLogIndex: 0,
    prevLogTerm: 0,
    entries: [{ term: 3, command: { op: 'delete', key: 'k', requestId: 'r2' } }],
    leaderCommit: 0,
  });
  assert.deepEqual(conflictReply, { term: 3, success: true });
  raft.stop();

  saved = storage.load();
  assert.equal(saved.currentTerm, 3);
  assert.equal(saved.votedFor, null);
  assert.deepEqual(saved.log, [
    { term: 0, command: null },
    { term: 3, command: { op: 'delete', key: 'k', requestId: 'r2' } },
  ]);
});

test('restarting the whole cluster restores committed KV state, terms, logs, and dedupe results', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const firstLeader = await cluster.waitForLeader();
  const client = makeClient(cluster, firstLeader.id);

  await client.set('removed', 'gone soon');
  await client.set('kept', { version: 1 });
  assert.equal((await client.delete('removed')).deleted, true);

  const writeReply = await cluster.post(firstLeader.id, '/kv/set', {
    key: 'dedupe',
    value: 'original',
    requestId: 'persist-dedupe-1',
  });
  assert.equal(writeReply.status, 200);
  const targetIndex = writeReply.body.index;

  for (const id of cluster.ids) {
    await cluster.waitForNode(
      id,
      (status) => status.lastApplied >= targetIndex,
      { label: `applied >= ${targetIndex}` },
    );
  }

  const oldTerm = firstLeader.term;
  await cluster.stopAll();

  for (const id of cluster.ids) {
    const saved = cluster.readPersistedState(id);
    assert.ok(saved.currentTerm >= oldTerm);
    assert.ok(saved.log.length >= targetIndex + 1);
    assert.deepEqual(saved.log[0], { term: 0, command: null });
    assert.ok(saved.votedFor === null || Number.isInteger(saved.votedFor));
  }

  // Restart every node using the same data directories.
  for (const id of cluster.ids) cluster.spawnNode(id);
  const secondLeader = await cluster.waitForLeader();
  assert.ok(secondLeader.term > oldTerm);

  const restartedClient = makeClient(cluster, secondLeader.id);
  assert.deepEqual(await restartedClient.get('removed'), { ok: true, found: false });
  assert.deepEqual(await restartedClient.get('kept'), {
    ok: true,
    found: true,
    value: { version: 1 },
  });
  assert.deepEqual(await restartedClient.get('dedupe'), {
    ok: true,
    found: true,
    value: 'original',
  });

  // The applied-request table is rebuilt from the committed log, so a retry
  // after a full restart still returns the original cached result.
  const duplicate = await cluster.post(secondLeader.id, '/kv/set', {
    key: 'dedupe',
    value: 'changed',
    requestId: 'persist-dedupe-1',
  });
  assert.equal(duplicate.status, 200);
  assert.deepEqual(await restartedClient.get('dedupe'), {
    ok: true,
    found: true,
    value: 'original',
  });

  await restartedClient.set('after-restart', [1, 2, 3]);
  assert.deepEqual(await restartedClient.get('after-restart'), {
    ok: true,
    found: true,
    value: [1, 2, 3],
  });
});

test('a dead leader restarts from disk, catches up, and the cluster continues after another failover', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const firstLeader = await cluster.waitForLeader();
  const firstClient = makeClient(cluster, firstLeader.id);
  await firstClient.set('durable', 'yes');

  const savedBeforeCrash = cluster.readPersistedState(firstLeader.id);
  assert.equal(savedBeforeCrash.currentTerm, firstLeader.term);
  assert.ok(savedBeforeCrash.log.length >= 3);

  const oldLeaderId = firstLeader.id;
  await cluster.stopNode(oldLeaderId);

  const secondLeader = await cluster.waitForLeader({ excludeIds: [oldLeaderId] });
  const secondClient = makeClient(cluster, secondLeader.id);
  assert.ok(secondLeader.term > firstLeader.term);

  const afterReply = await cluster.post(secondLeader.id, '/kv/set', {
    key: 'after',
    value: 'committed while old leader was down',
    requestId: 'after-1',
  });
  assert.equal(afterReply.status, 200);
  const afterIndex = afterReply.body.index;

  const otherFollower = cluster.ids.find(
    (id) => id !== oldLeaderId && id !== secondLeader.id,
  );
  await cluster.waitForNode(
    otherFollower,
    (status) => status.lastApplied >= afterIndex,
    { label: `follower applied >= ${afterIndex}` },
  );

  // Restart the old leader with the same data directory. It begins as a
  // follower and catches up through normal AppendEntries.
  cluster.spawnNode(oldLeaderId);
  const restarted = await cluster.waitForNode(
    oldLeaderId,
    (status) => status.role === 'follower' &&
      status.leaderId === secondLeader.id &&
      status.lastApplied >= afterIndex,
    { label: 'restarted node to catch up as follower' },
  );
  assert.ok(restarted.term >= secondLeader.term);
  assert.ok(restarted.logLength >= afterIndex);

  const savedAfterRestart = cluster.readPersistedState(oldLeaderId);
  assert.ok(savedAfterRestart.log.some((entry) =>
    entry.command &&
    entry.command.op === 'set' &&
    entry.command.key === 'after' &&
    entry.command.requestId === 'after-1'));
  assert.ok(savedAfterRestart.log.some((entry) =>
    entry.command && entry.command.op === 'set' && entry.command.key === 'durable'));

  // Fail over again. Either the restarted node or the other follower may win;
  // both have the full log. The client still points at the now-dead second leader.
  await cluster.stopNode(secondLeader.id);
  const thirdLeader = await cluster.waitForLeader({
    excludeIds: [secondLeader.id],
  });
  assert.ok(thirdLeader.id === oldLeaderId || thirdLeader.id === otherFollower);
  assert.ok(thirdLeader.term > secondLeader.term);

  assert.deepEqual(await secondClient.get('durable'), {
    ok: true,
    found: true,
    value: 'yes',
  });
  assert.deepEqual(await secondClient.get('after'), {
    ok: true,
    found: true,
    value: 'committed while old leader was down',
  });
  await secondClient.set('post-failover', 'works');
  assert.deepEqual(await secondClient.get('post-failover'), {
    ok: true,
    found: true,
    value: 'works',
  });
});

test('a node with corrupt persisted state fails to start instead of silently resetting', async (t) => {
  const dataRoot = makeTempDir(t, 'raft-kv-corrupt-');
  const nodeDir = path.join(dataRoot, 'node-1');
  fs.mkdirSync(nodeDir, { recursive: true });
  fs.writeFileSync(path.join(nodeDir, 'raft-state.json'), '{"version":1,');

  const [port] = await getFreePorts(1);
  const child = spawn(process.execPath, ['server.js', '1'], {
    cwd: ROOT,
    env: {
      ...process.env,
      RAFT_CONFIG: JSON.stringify({ 1: `http://127.0.0.1:${port}` }),
      RAFT_DATA_DIR: dataRoot,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
  });

  let stderr = '';
  child.stderr.on('data', (chunk) => { stderr += chunk.toString(); });

  const exitCode = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error(`server with corrupt state did not exit\nstderr: ${stderr}`));
    }, 5000);
    child.once('exit', (code) => {
      clearTimeout(timer);
      resolve(code);
    });
  });

  assert.notEqual(exitCode, 0);
  assert.match(stderr, /failed to load persisted state/);
  assert.match(stderr, /corrupt Raft state/);
});
