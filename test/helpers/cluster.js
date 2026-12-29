const { spawn } = require('node:child_process');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..', '..');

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
  for (let i = 0; i < count; i += 1) {
    ports.push(await getFreePort());
  }
  return ports;
}

class TestCluster {
  constructor(config, timings, dataDir, ownsDataDir) {
    this.config = config;
    this.ids = Object.keys(config).map(Number);
    this.timings = timings;
    this.dataDir = dataDir;
    this.ownsDataDir = ownsDataDir;
    this.nodes = new Map(); // id -> { child, output, exited, exitPromise }
  }

  spawnNode(id) {
    const existing = this.nodes.get(id);
    if (existing && !existing.exited) {
      throw new Error(`node ${id} is already running`);
    }

    let child;
    try {
      child = spawn(process.execPath, ['server.js', String(id)], {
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
    } catch (err) {
      throw new Error(`failed to spawn node ${id}: ${err.message}`);
    }

    const record = { id, child, output: '', exited: false };
    const capture = (chunk) => {
      record.output += chunk.toString();
      if (record.output.length > 100000) {
        record.output = record.output.slice(-100000);
      }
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
    return record;
  }

  async start() {
    for (const id of this.ids) this.spawnNode(id);
    await this.waitForLeader();
    return this;
  }

  async stopNode(id, signal = 'SIGKILL') {
    const record = this.nodes.get(id);
    if (!record || record.exited) return;
    record.child.kill(signal);
    await Promise.race([
      record.exitPromise,
      new Promise((resolve) => setTimeout(resolve, 3000)),
    ]);
  }

  async stopAll() {
    await Promise.all(
      this.ids.map((id) => this.stopNode(id).catch(() => {})),
    );
  }

  async destroy() {
    await this.stopAll();
    if (this.ownsDataDir) {
      fs.rmSync(this.dataDir, {
        recursive: true,
        force: true,
        maxRetries: 5,
        retryDelay: 100,
      });
    }
  }

  stateFilePath(id) {
    return path.join(this.dataDir, `node-${id}`, 'raft-state.json');
  }

  readPersistedState(id) {
    return JSON.parse(fs.readFileSync(this.stateFilePath(id), 'utf8'));
  }

  runningIds() {
    return this.ids.filter((id) => {
      const record = this.nodes.get(id);
      return record && !record.exited;
    });
  }

  async restartNode(id) {
    await this.stopNode(id);
    return this.spawnNode(id);
  }

  async waitForPersistedLog(id, predicate, { timeoutMs = 8000, label = 'persisted log condition' } = {}) {
    const deadline = Date.now() + timeoutMs;
    let lastError = null;

    while (Date.now() < deadline) {
      try {
        const saved = this.readPersistedState(id);
        if (predicate(saved)) return saved;
        lastError = null;
      } catch (err) {
        lastError = err;
      }
      await new Promise((resolve) => setTimeout(resolve, 30));
    }

    throw new Error(
      `node ${id} persisted log did not satisfy ${label} in time` +
      (lastError ? ` (${lastError.message})` : '') +
      `\n${this.logs()}`,
    );
  }

  async waitForConvergence(ids, index, options = {}) {
    for (const id of ids) {
      await this.waitForNode(
        id,
        (status) => status.lastApplied >= index,
        {
          timeoutMs: options.timeoutMs || 8000,
          label: options.label || `applied >= ${index}`,
        },
      );
    }
  }

  async post(id, pathName, body, { timeoutMs = 6000, headers = {} } = {}) {
    const res = await fetch(this.config[id] + pathName, {
      method: 'POST',
      headers: { 'content-type': 'application/json', ...headers },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
    const text = await res.text();
    let parsed = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = text;
    }
    return { status: res.status, body: parsed };
  }

  async getStatus(id, { timeoutMs = 500 } = {}) {
    const res = await fetch(this.config[id] + '/status', {
      method: 'GET',
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!res.ok) throw new Error(`status request to node ${id} failed with ${res.status}`);
    return res.json();
  }

  logs() {
    return this.ids.map((id) => {
      const record = this.nodes.get(id);
      return `--- node ${id} ---\n${record ? record.output : '(not started)'}`;
    }).join('\n');
  }

  async waitForNode(id, predicate = () => true, { timeoutMs = 8000, label = 'condition' } = {}) {
    const deadline = Date.now() + timeoutMs;
    let lastError = null;

    while (Date.now() < deadline) {
      const record = this.nodes.get(id);
      if (!record || record.exited) {
        throw new Error(`node ${id} exited before satisfying ${label}\n${this.logs()}`);
      }
      try {
        const status = await this.getStatus(id, { timeoutMs: 300 });
        if (predicate(status)) return status;
        lastError = null;
      } catch (err) {
        lastError = err;
      }
      await new Promise((resolve) => setTimeout(resolve, 50));
    }

    throw new Error(
      `node ${id} did not satisfy ${label} in time` +
      (lastError ? ` (${lastError.message})` : '') +
      `\n${this.logs()}`,
    );
  }

  async waitForLeader({ excludeIds = [], timeoutMs = 10000 } = {}) {
    const excluded = new Set(excludeIds);
    const deadline = Date.now() + timeoutMs;
    let lastStatuses = '';

    while (Date.now() < deadline) {
      const statuses = [];
      for (const id of this.ids) {
        if (excluded.has(id)) continue;
        const record = this.nodes.get(id);
        if (!record || record.exited) continue;
        try {
          statuses.push(await this.getStatus(id, { timeoutMs: 300 }));
        } catch {
          // Node may still be starting or may be unreachable.
        }
      }

      lastStatuses = JSON.stringify(statuses);
      const leader = statuses.find((status) => status.role === 'leader' && status.ready);
      if (leader) return leader;
      await new Promise((resolve) => setTimeout(resolve, 60));
    }

    throw new Error(`no ready leader was elected in time; statuses=${lastStatuses}\n${this.logs()}`);
  }
}

async function startCluster(options = {}) {
  const ports = options.ports || await getFreePorts(3);
  const config = {};
  ports.forEach((port, index) => {
    config[index + 1] = `http://127.0.0.1:${port}`;
  });

  const timings = {
    RAFT_HEARTBEAT_MS: '60',
    RAFT_ELECTION_MIN_MS: '450',
    RAFT_ELECTION_JITTER_MS: '300',
    RAFT_RPC_TIMEOUT_MS: '300',
    RAFT_REQUEST_TIMEOUT_MS: '1800',
    ...(options.timings || {}),
  };

  const ownsDataDir = !options.dataDir;
  const dataDir = options.dataDir || fs.mkdtempSync(path.join(os.tmpdir(), 'raft-kv-test-'));

  const cluster = new TestCluster(config, timings, dataDir, ownsDataDir);
  await cluster.start();
  return cluster;
}

module.exports = { startCluster, getFreePorts };
