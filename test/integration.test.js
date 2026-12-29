const test = require('node:test');
const assert = require('node:assert/strict');
const { startCluster } = require('./helpers/cluster');
const { createClient } = require('../client');

function makeClient(cluster, leaderId = null) {
  return createClient({
    config: cluster.config,
    leaderId,
    timeoutMs: 7000,
    attemptTimeoutMs: 1000,
  });
}

test('set, get, and delete work through the leader while followers reject clients', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const leader = await cluster.waitForLeader();
  const client = makeClient(cluster, leader.id);

  const setReply = await client.set('alpha', { n: 1 });
  assert.equal(setReply.ok, true);
  assert.equal(typeof setReply.index, 'number');

  assert.deepEqual(await client.get('alpha'), {
    ok: true,
    found: true,
    value: { n: 1 },
  });

  await client.set('alpha', [1, 2, 3]);
  assert.deepEqual((await client.get('alpha')).value, [1, 2, 3]);

  await client.set('nullable', null);
  assert.deepEqual(await client.get('nullable'), {
    ok: true,
    found: true,
    value: null,
  });

  const deleted = await client.delete('alpha');
  assert.equal(deleted.ok, true);
  assert.equal(deleted.deleted, true);
  assert.deepEqual(await client.get('alpha'), { ok: true, found: false });

  const deletedAgain = await client.delete('alpha');
  assert.equal(deletedAgain.deleted, false);

  const followerId = cluster.ids.find((id) => id !== leader.id);
  const followerSet = await cluster.post(followerId, '/kv/set', {
    key: 'blocked',
    value: 1,
    requestId: 'follower-set',
  });
  assert.equal(followerSet.status, 409);
  assert.equal(followerSet.body.error, 'not_leader');
  assert.equal(followerSet.body.leaderId, leader.id);

  const followerGet = await cluster.post(followerId, '/kv/get', { key: 'alpha' });
  assert.equal(followerGet.status, 409);
  assert.equal(followerGet.body.error, 'not_leader');
  assert.equal(followerGet.body.leaderId, leader.id);

  const followerDelete = await cluster.post(followerId, '/kv/delete', {
    key: 'nullable',
    requestId: 'follower-delete',
  });
  assert.equal(followerDelete.status, 409);

  assert.deepEqual(await client.get('blocked'), { ok: true, found: false });
  assert.deepEqual(await client.get('nullable'), { ok: true, found: true, value: null });

  const badSet = await cluster.post(leader.id, '/kv/set', { key: '', value: 1 });
  assert.equal(badSet.status, 400);
  assert.equal(badSet.body.error, 'invalid_request');

  const badGet = await cluster.post(leader.id, '/kv/get', {});
  assert.equal(badGet.status, 400);

  const oldCommand = await cluster.post(leader.id, '/command', { command: { op: 'set' } });
  assert.equal(oldCommand.status, 404);
});

test('committed state survives leader failover and the client finds the new leader', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const firstLeader = await cluster.waitForLeader();
  const client = makeClient(cluster, firstLeader.id);

  await client.set('persist', { version: 1 });
  await client.set('remove-me', 'temporary');
  assert.equal((await client.delete('remove-me')).deleted, true);

  await cluster.stopNode(firstLeader.id);

  const secondLeader = await cluster.waitForLeader({ excludeIds: [firstLeader.id] });
  assert.notEqual(secondLeader.id, firstLeader.id);
  assert.ok(secondLeader.term > firstLeader.term);

  // Client still has the dead leader as its hint and must recover by itself.
  assert.equal(client.getLeaderId(), firstLeader.id);
  assert.deepEqual(await client.get('persist'), {
    ok: true,
    found: true,
    value: { version: 1 },
  });
  assert.equal(client.getLeaderId(), secondLeader.id);
  assert.deepEqual(await client.get('remove-me'), { ok: true, found: false });

  const reply = await client.set('after-failover', 'yes');
  assert.equal(reply.ok, true);
  assert.deepEqual(await client.get('after-failover'), {
    ok: true,
    found: true,
    value: 'yes',
  });

  assert.equal((await client.delete('persist')).deleted, true);
  assert.deepEqual(await client.get('persist'), { ok: true, found: false });
});

test('retrying the same requestId does not reapply a write', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const leader = await cluster.waitForLeader();
  const client = makeClient(cluster, leader.id);

  const first = await cluster.post(leader.id, '/kv/set', {
    key: 'idempotent',
    value: 'first',
    requestId: 'retry-set-1',
  });
  assert.equal(first.status, 200);
  assert.equal(first.body.ok, true);

  const duplicate = await cluster.post(leader.id, '/kv/set', {
    key: 'idempotent',
    value: 'second',
    requestId: 'retry-set-1',
  });
  assert.equal(duplicate.status, 200);
  assert.deepEqual(await client.get('idempotent'), {
    ok: true,
    found: true,
    value: 'first',
  });

  const firstDelete = await cluster.post(leader.id, '/kv/delete', {
    key: 'idempotent',
    requestId: 'retry-delete-1',
  });
  assert.equal(firstDelete.body.deleted, true);

  // The cached result is returned even though the key is now gone.
  const duplicateDelete = await cluster.post(leader.id, '/kv/delete', {
    key: 'idempotent',
    requestId: 'retry-delete-1',
  });
  assert.equal(duplicateDelete.body.deleted, true);

  const freshDelete = await cluster.post(leader.id, '/kv/delete', {
    key: 'idempotent',
    requestId: 'retry-delete-2',
  });
  assert.equal(freshDelete.body.deleted, false);
  assert.deepEqual(await client.get('idempotent'), { ok: true, found: false });
});

test('a leader without a quorum neither acknowledges writes nor serves reads', async (t) => {
  const cluster = await startCluster();
  t.after(() => cluster.destroy());

  const leader = await cluster.waitForLeader();
  const client = makeClient(cluster, leader.id);
  await client.set('before', 'committed');

  for (const id of cluster.ids) {
    if (id !== leader.id) await cluster.stopNode(id);
  }

  const uncommitted = await cluster.post(leader.id, '/kv/set', {
    key: 'after',
    value: 'must-not-acknowledge',
    requestId: 'no-quorum-set',
  }, { timeoutMs: 6000 });
  assert.equal(uncommitted.status, 503);
  assert.equal(uncommitted.body.error, 'unavailable');

  const staleRead = await cluster.post(leader.id, '/kv/get', { key: 'before' });
  assert.equal(staleRead.status, 503);
  assert.equal(staleRead.body.error, 'unavailable');

  // This node still believes it is leader, but it must not have applied or
  // acknowledged the entry.
  const status = await cluster.getStatus(leader.id);
  assert.equal(status.role, 'leader');
  assert.equal(status.ready, true);
});
