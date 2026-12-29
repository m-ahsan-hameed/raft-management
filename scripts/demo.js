const { spawn } = require('node:child_process');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { createClient } = require('../client');

const ROOT = path.resolve(__dirname, '..');

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

async function getFreePorts(count) {
  const ports = [];
  for (let i = 0; i < count; i += 1) ports.push(await getFreePort());
  return ports;
}

let stepCounter = 0;

function step(title) {
  stepCounter += 1;
  console.log(`\n[${stepCounter}] ${title}`);
}

function info(message) {
  console.log(`    ${message}`);
}

function check(condition, message) {
  if (!condition) throw new Error(`Assertion failed: ${message}`);
  console.log(`    PASS  ${message}`);
}

class DemoCluster {
  constructor(ports) {
    this.config = {};
    ports.forEach((port, index) => {
      this.config[index + 1] = `http://127.0.0.1:${port}`;
    });
    this.ids = Object.keys(this.config).map(Number);
    this.dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'raft-kv-demo-'));
    this.nodes = new Map();
    this.timings = {
      RAFT_HEARTBEAT_MS: '120',
      RAFT_ELECTION_MIN_MS: '500',
      RAFT_ELECTION_JITTER_MS: '350',
      RAFT_RPC_TIMEOUT_MS: '400',
      RAFT_REQUEST_TIMEOUT_MS: '3000',
    };
  }

  spawnNode(id) {
    const existing = this.nodes.get(id);
    if (existing && !existing.exited) {
      throw new Error(`node ${id} is already running`);
    }

    const child = spawn(process.execPath, ['server.js', String(id)], {
      cwd: ROOT,
      env: {
        ...process.env,
        RAFT_CONFIG: JSON.stringify(this.config),
        RAFT_DATA_DIR: this.dataDir,
        ...this.timings,
      },
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    const record = { id, child, output: '', exited: false };
    const capture = (chunk) => {
      record.output += chunk.toString();
      if (record.output.length > 80000) record.output = record.output.slice(-80000);
    };
    child.stdout.on('data', capture);
    child.stderr.on('data', capture);
    record.exitPromise = new Promise((resolve) => {
      child.once('exit', () => {
        record.exited = true;
        resolve();
      });
    });
    this.nodes.set(id, record);
  }

  async stopNode(id) {
    const record = this.nodes.get(id);
    if (!record || record.exited) return;
    record.child.kill('SIGKILL');
    await Promise.race([record.exitPromise, sleep(3000)]);
  }

  async stopAll() {
    await Promise.all(this.ids.map((id) => this.stopNode(id).catch(() => {})));
  }

  async destroy() {
    await this.stopAll();
    fs.rmSync(this.dataDir, {
      recursive: true,
      force: true,
      maxRetries: 5,
      retryDelay: 100,
    });
  }

  logs() {
    return this.ids.map((id) => {
      const record = this.nodes.get(id);
      return `--- node ${id} ---\n${record ? record.output : '(not started)'}`;
    }).join('\n');
  }

  async getStatus(id) {
    const res = await fetch(this.config[id] + '/status', {
      method: 'GET',
      signal: AbortSignal.timeout(400),
    });
    if (!res.ok) throw new Error(`status request failed with ${res.status}`);
    return res.json();
  }

  async post(id, pathName, body) {
    const res = await fetch(this.config[id] + pathName, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(6000),
    });
    return {
      status: res.status,
      body: await res.json(),
    };
  }

  readPersistedState(id) {
    return JSON.parse(fs.readFileSync(
      path.join(this.dataDir, `node-${id}`, 'raft-state.json'),
      'utf8',
    ));
  }

  async waitFor(checkFn, { timeoutMs = 10000, intervalMs = 60, label = 'condition' } = {}) {
    const deadline = Date.now() + timeoutMs;
    let lastStatuses = null;

    while (Date.now() < deadline) {
      const statuses = [];
      for (const id of this.ids) {
        const record = this.nodes.get(id);
        if (!record || record.exited) continue;
        try {
          statuses.push(await this.getStatus(id));
        } catch {
          // Node may still be starting.
        }
      }
      lastStatuses = statuses;
      const result = checkFn(statuses);
      if (result) return result;
      await sleep(intervalMs);
    }

    throw new Error(`timed out waiting for ${label}; statuses=${JSON.stringify(lastStatuses)}`);
  }

  async waitForLeader({ excludeIds = [] } = {}) {
    const excluded = new Set(excludeIds);
    return this.waitFor(
      (statuses) => statuses.find(
        (status) => !excluded.has(status.id) && status.role === 'leader' && status.ready,
      ),
      { label: 'a ready leader' },
    );
  }

  async waitForNode(id, predicate, { timeoutMs = 10000, intervalMs = 60, label = 'condition' } = {}) {
    const deadline = Date.now() + timeoutMs;
    let lastError = null;

    while (Date.now() < deadline) {
      const record = this.nodes.get(id);
      if (!record || record.exited) {
        throw new Error(`node ${id} exited while waiting for ${label}`);
      }
      try {
        const status = await this.getStatus(id);
        if (predicate(status)) return status;
        lastError = null;
      } catch (err) {
        lastError = err;
      }
      await sleep(intervalMs);
    }

    throw new Error(
      `timed out waiting for ${label} on node ${id}` +
      (lastError ? ` (${lastError.message})` : ''),
    );
  }
}

async function main() {
  const cluster = new DemoCluster(await getFreePorts(3));
  const clientOptions = {
    config: cluster.config,
    timeoutMs: 12000,
    attemptTimeoutMs: 1500,
  };

  try {
    step('Start a three-node Raft cluster');
    info(`Ports: ${cluster.ids.map((id) => cluster.config[id]).join(', ')}`);
    info(`Data directory: ${cluster.dataDir}`);
    for (const id of cluster.ids) cluster.spawnNode(id);
    let leader = await cluster.waitForLeader();
    info(`Node ${leader.id} is leader for term ${leader.term}`);
    check(leader.role === 'leader' && leader.ready, 'a leader committed its no-op and is ready');

    step('Exercise set, get, overwrite, and delete through the leader');
    let client = createClient({ ...clientOptions, leaderId: leader.id });

    const setReply = await client.set('greeting', 'hello');
    info(`set greeting hello -> ${JSON.stringify(setReply)}`);
    check(setReply.ok === true, 'set succeeded through the leader');

    let getReply = await client.get('greeting');
    info(`get greeting -> ${JSON.stringify(getReply)}`);
    check(getReply.ok && getReply.found && getReply.value === 'hello', 'get returned the stored value');

    await client.set('greeting', { text: 'hello', count: 2 });
    getReply = await client.get('greeting');
    info(`overwrite + get greeting -> ${JSON.stringify(getReply)}`);
    check(
      getReply.ok && getReply.found && JSON.stringify(getReply.value) === JSON.stringify({ text: 'hello', count: 2 }),
      'overwrite replaced the value with a JSON object',
    );

    await client.set('temporary', 'remove-me');
    const deleteReply = await client.delete('temporary');
    info(`delete temporary -> ${JSON.stringify(deleteReply)}`);
    check(deleteReply.ok && deleteReply.deleted === true, 'delete reported the key existed');

    getReply = await client.get('temporary');
    info(`get temporary -> ${JSON.stringify(getReply)}`);
    check(getReply.ok && getReply.found === false, 'deleted key is reported as missing');

    step('Show that followers reject client writes with a leader hint');
    const followerId = cluster.ids.find((id) => id !== leader.id);
    const followerReply = await cluster.post(followerId, '/kv/set', {
      key: 'blocked',
      value: 'not-allowed',
      requestId: 'demo-follower-write',
    });
    info(`direct write to follower ${followerId} -> HTTP ${followerReply.status} ${JSON.stringify(followerReply.body)}`);
    check(
      followerReply.status === 409 &&
      followerReply.body.error === 'not_leader' &&
      followerReply.body.leaderId === leader.id,
      'follower rejected the write and returned the leader id',
    );
    check((await client.get('blocked')).found === false, 'rejected follower write did not modify state');

    step('Crash the leader and verify committed state survives failover');
    const crashWrite = await client.set('survives', 'committed-before-crash');
    info(`set survives committed-before-crash -> ${JSON.stringify(crashWrite)}`);

    const crashedLeaderId = leader.id;
    const crashedLeaderTerm = leader.term;
    await cluster.stopNode(crashedLeaderId);
    info(`killed node ${crashedLeaderId} with SIGKILL`);

    const newLeader = await cluster.waitForLeader({ excludeIds: [crashedLeaderId] });
    info(`Node ${newLeader.id} is the new leader for term ${newLeader.term}`);
    check(
      newLeader.id !== crashedLeaderId && newLeader.term > crashedLeaderTerm,
      'a different node won a higher-term election',
    );
    leader = newLeader;

    // The client still remembers the crashed leader. It must retry and find the new one.
    getReply = await client.get('survives');
    info(`get survives (client started with stale leader hint) -> ${JSON.stringify(getReply)}`);
    check(
      getReply.ok && getReply.found && getReply.value === 'committed-before-crash',
      'client retried against the new leader and read the committed value',
    );
    check(client.getLeaderId() === newLeader.id, 'client updated its leader hint');

    const afterCrash = await client.set('after-failover', 'ok');
    info(`set after-failover ok -> ${JSON.stringify(afterCrash)}`);
    check(afterCrash.ok === true, 'new leader accepts writes');

    step('Restart the crashed node and show it rejoins from disk');
    cluster.spawnNode(crashedLeaderId);
    const rejoined = await cluster.waitForNode(
      crashedLeaderId,
      (status) => status.role === 'follower' &&
        status.leaderId === newLeader.id &&
        status.lastApplied >= afterCrash.index,
      { label: 'restarted node to catch up' },
    );
    const savedAfterRejoin = cluster.readPersistedState(crashedLeaderId);
    info(
      `node ${crashedLeaderId}: term=${rejoined.term}, role=${rejoined.role}, ` +
      `logLength=${rejoined.logLength}, lastApplied=${rejoined.lastApplied}`,
    );
    check(
      rejoined.role === 'follower' && rejoined.term >= newLeader.term,
      'restarted node loaded its persisted term and rejoined as follower',
    );
    check(
      savedAfterRejoin.log.some((entry) =>
        entry.command && entry.command.op === 'set' && entry.command.key === 'survives'),
      'restarted node retained the pre-crash log entry for "survives"',
    );
    check(
      savedAfterRejoin.log.length >= afterCrash.index + 1,
      'restarted node caught up and persisted entries committed while it was down',
    );

    step('Restart the entire cluster with the same data directories');
    const termBeforeRestart = leader.term;
    await cluster.stopAll();
    info('stopped all nodes');

    for (const id of cluster.ids) cluster.spawnNode(id);
    const leaderAfterRestart = await cluster.waitForLeader();
    info(`Node ${leaderAfterRestart.id} is leader for term ${leaderAfterRestart.term}`);
    check(
      leaderAfterRestart.term > termBeforeRestart,
      'restarted cluster elected a leader in a higher term',
    );

    const restartedClient = createClient({ ...clientOptions, leaderId: leaderAfterRestart.id });
    const expectedAfterRestart = new Map([
      ['survives', 'committed-before-crash'],
      ['after-failover', 'ok'],
      ['greeting', { text: 'hello', count: 2 }],
    ]);
    for (const [key, expectedValue] of expectedAfterRestart) {
      const current = await restartedClient.get(key);
      info(`get ${key} -> ${JSON.stringify(current)}`);
      assert.deepEqual(current, { ok: true, found: true, value: expectedValue });
      check(true, `restored value for "${key}"`);
    }

    const removed = await restartedClient.get('temporary');
    check(removed.ok && removed.found === false, 'deleted key stayed deleted after restart');

    const finalWrite = await restartedClient.set('final', 'persistence-works');
    const finalRead = await restartedClient.get('final');
    info(`set/get final -> ${JSON.stringify(finalWrite)} / ${JSON.stringify(finalRead)}`);
    check(
      finalRead.ok && finalRead.found && finalRead.value === 'persistence-works',
      'restarted cluster accepts new writes',
    );

    console.log('\nDEMO PASSED');
  } catch (err) {
    console.error(`\nDEMO FAILED: ${err.message}`);
    console.error(cluster.logs());
    process.exitCode = 1;
  } finally {
    await cluster.destroy();
  }
}

main().catch((err) => {
  console.error('DEMO FAILED:', err);
  process.exitCode = 1;
});
