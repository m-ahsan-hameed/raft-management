const test = require('node:test');
const assert = require('node:assert/strict');
const { startCluster } = require('./helpers/cluster');
const { createClient } = require('../client');

function makeClient(cluster, leaderId = null) {
  return createClient({
    config: cluster.config,
    leaderId,
    timeoutMs: 9000,
    attemptTimeoutMs: 1000,
  });
}

function hasRequestId(saved, requestId) {
  return saved.log.some((entry) =>
    entry.command && entry.command.requestId === requestId);
}

test('a crashed leader discards its uncommitted entry when it restarts', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const originalLeader = await cluster.waitForLeader();
  const client = makeClient(cluster, originalLeader.id);

  const initial = await client.set('crash-key', 'committed');
  await cluster.waitForConvergence(cluster.ids, initial.index);

  const followers = cluster.ids.filter((id) => id !== originalLeader.id);
  for (const id of followers) await cluster.stopNode(id);

  // The leader still accepts and persists the entry locally, but cannot commit it.
  const uncommittedRequestId = 'uncommitted-crash-1';
  const pendingWrite = cluster.post(originalLeader.id, '/kv/set', {
    key: 'crash-key',
    value: 'uncommitted-value',
    requestId: uncommittedRequestId,
  }, { timeoutMs: 6000 }).then(
    (res) => ({ completed: true, res }),
    () => ({ completed: false }),
  );

  const crashedState = await cluster.waitForPersistedLog(
    originalLeader.id,
    (saved) => hasRequestId(saved, uncommittedRequestId),
    { label: 'uncommitted entry to be persisted' },
  );

  const uncommittedEntry = crashedState.log.find(
    (entry) => entry.command && entry.command.requestId === uncommittedRequestId,
  );
  assert.equal(uncommittedEntry.command.value, 'uncommitted-value');

  // Crash the leader while the entry is uncommitted.
  await cluster.stopNode(originalLeader.id);

  const outcome = await pendingWrite;
  if (outcome.completed) {
    assert.notEqual(outcome.res.status, 200, 'an uncommitted write must not succeed');
    assert.equal(outcome.res.body.ok, false);
  }

  // Restart the two followers. They elect a new leader and commit a replacement.
  for (const id of followers) cluster.spawnNode(id);
  const newLeader = await cluster.waitForLeader({
    excludeIds: [originalLeader.id],
  });
  assert.ok(followers.includes(newLeader.id));
  assert.ok(newLeader.term > originalLeader.term);

  const newLeaderBeforeReplacement = cluster.readPersistedState(newLeader.id);
  assert.equal(hasRequestId(newLeaderBeforeReplacement, uncommittedRequestId), false);

  const replacement = await cluster.post(newLeader.id, '/kv/set', {
    key: 'crash-key',
    value: 'replacement-value',
    requestId: 'replacement-1',
  });
  assert.equal(replacement.status, 200);
  const replacementIndex = replacement.body.index;

  await cluster.waitForConvergence(followers, replacementIndex);
  const newClient = makeClient(cluster, newLeader.id);
  assert.deepEqual(await newClient.get('crash-key'), {
    ok: true,
    found: true,
    value: 'replacement-value',
  });

  // Restart the crashed leader. It must truncate its conflicting uncommitted
  // suffix and adopt the new leader's log.
  cluster.spawnNode(originalLeader.id);
  const rejoined = await cluster.waitForNode(
    originalLeader.id,
    (status) => status.role === 'follower' &&
      status.leaderId === newLeader.id &&
      status.lastApplied >= replacementIndex,
    { label: 'crashed leader to truncate and catch up' },
  );
  assert.ok(rejoined.term >= newLeader.term);

  const finalState = cluster.readPersistedState(originalLeader.id);
  assert.equal(hasRequestId(finalState, uncommittedRequestId), false);
  assert.equal(hasRequestId(finalState, 'replacement-1'), true);
  assert.deepEqual(finalState.log[replacementIndex].command, {
    op: 'set',
    key: 'crash-key',
    value: 'replacement-value',
    requestId: 'replacement-1',
  });

  assert.deepEqual(await newClient.get('crash-key'), {
    ok: true,
    found: true,
    value: 'replacement-value',
  });
});

test('repeated crash/failover cycles preserve every acknowledged write', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  let leader = await cluster.waitForLeader();
  const initialTerm = leader.term;
  let client = makeClient(cluster, leader.id);

  const expected = new Map();
  await client.set('cycle-0', 'value-0');
  expected.set('cycle-0', 'value-0');

  for (let cycle = 1; cycle <= 3; cycle += 1) {
    const key = `cycle-${cycle}`;
    const value = `value-${cycle}`;
    const writeReply = await client.set(key, value);
    expected.set(key, value);

    const crashedLeaderId = leader.id;
    const crashedLeaderTerm = leader.term;
    await cluster.stopNode(crashedLeaderId);

    const newLeader = await cluster.waitForLeader({
      excludeIds: [crashedLeaderId],
    });
    assert.notEqual(newLeader.id, crashedLeaderId);
    assert.ok(newLeader.term > crashedLeaderTerm);

    leader = newLeader;
    client = makeClient(cluster, newLeader.id);

    for (const [expectedKey, expectedValue] of expected) {
      assert.deepEqual(await client.get(expectedKey), {
        ok: true,
        found: true,
        value: expectedValue,
      });
    }

    const catchUpIndex = Math.max(newLeader.commitIndex, writeReply.index);
    cluster.spawnNode(crashedLeaderId);
    const restarted = await cluster.waitForNode(
      crashedLeaderId,
      (status) => status.role === 'follower' &&
        status.leaderId === newLeader.id &&
        status.lastApplied >= catchUpIndex,
      { label: `cycle ${cycle} restarted node to catch up` },
    );
    assert.ok(restarted.term >= newLeader.term);
  }

  assert.ok(leader.term > initialTerm);
  assert.equal(expected.size, 4);
  for (const [key, value] of expected) {
    assert.deepEqual(await client.get(key), {
      ok: true,
      found: true,
      value,
    });
  }
});

test('a lagging crashed node cannot win leadership over an up-to-date node', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const originalLeader = await cluster.waitForLeader();
  const client = makeClient(cluster, originalLeader.id);

  const initial = await client.set('base', 'v0');
  await cluster.waitForConvergence(cluster.ids, initial.index);

  const laggingId = cluster.ids.find((id) => id !== originalLeader.id);
  const upToDateId = cluster.ids.find(
    (id) => id !== originalLeader.id && id !== laggingId,
  );

  // Let one follower miss the next writes.
  await cluster.stopNode(laggingId);

  const first = await cluster.post(originalLeader.id, '/kv/set', {
    key: 'lagging-key',
    value: 'after-lag-1',
    requestId: 'lag-1',
  });
  assert.equal(first.status, 200);

  const second = await cluster.post(originalLeader.id, '/kv/set', {
    key: 'lagging-key',
    value: 'after-lag-2',
    requestId: 'lag-2',
  });
  assert.equal(second.status, 200);
  const targetIndex = second.body.index;

  await cluster.waitForConvergence(
    [originalLeader.id, upToDateId],
    targetIndex,
    { label: `leader and up-to-date follower applied >= ${targetIndex}` },
  );

  const laggingBeforeRestart = cluster.readPersistedState(laggingId);
  assert.equal(hasRequestId(laggingBeforeRestart, 'lag-1'), false);
  assert.equal(hasRequestId(laggingBeforeRestart, 'lag-2'), false);

  // Crash everything, then restart the stale node before an up-to-date node.
  await cluster.stopAll();

  cluster.spawnNode(laggingId);
  await cluster.waitForNode(laggingId, () => true, {
    label: 'lagging node to be reachable',
  });

  cluster.spawnNode(upToDateId);
  const recoveredLeader = await cluster.waitForLeader({
    excludeIds: [originalLeader.id],
    timeoutMs: 12000,
  });
  assert.equal(recoveredLeader.id, upToDateId);

  const recoveredClient = makeClient(cluster, recoveredLeader.id);
  assert.deepEqual(await recoveredClient.get('base'), {
    ok: true,
    found: true,
    value: 'v0',
  });
  assert.deepEqual(await recoveredClient.get('lagging-key'), {
    ok: true,
    found: true,
    value: 'after-lag-2',
  });

  await cluster.waitForNode(
    laggingId,
    (status) => status.role === 'follower' &&
      status.leaderId === recoveredLeader.id &&
      status.lastApplied >= targetIndex,
    { label: 'lagging follower to catch up after losing election' },
  );

  const laggingAfterCatchUp = cluster.readPersistedState(laggingId);
  assert.equal(hasRequestId(laggingAfterCatchUp, 'lag-1'), true);
  assert.equal(hasRequestId(laggingAfterCatchUp, 'lag-2'), true);

  // Restart the final node and confirm the restored three-node cluster works.
  cluster.spawnNode(originalLeader.id);
  await cluster.waitForNode(
    originalLeader.id,
    (status) => status.role === 'follower' &&
      status.leaderId === recoveredLeader.id &&
      status.lastApplied >= targetIndex,
    { label: 'final node to rejoin' },
  );

  await recoveredClient.set('after-recovery', 'ok');
  assert.deepEqual(await recoveredClient.get('after-recovery'), {
    ok: true,
    found: true,
    value: 'ok',
  });
});
