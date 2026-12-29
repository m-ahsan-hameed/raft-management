const { randomUUID } = require('crypto');
const defaultConfig = require('./config');

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function createClient(options = {}) {
  const nodes = options.config || defaultConfig;
  const timeoutMs = options.timeoutMs ?? 10000;
  const attemptTimeoutMs = options.attemptTimeoutMs ?? 2000;
  let leaderId = options.leaderId ?? null;

  function allNodes() {
    return Object.entries(nodes).map(([nodeId, url]) => [Number(nodeId), url]);
  }

  function orderedNodes() {
    const entries = allNodes();
    if (leaderId === null || leaderId === undefined || !nodes[leaderId]) return entries;
    const first = entries.find(([nodeId]) => nodeId === leaderId);
    if (!first) return entries;
    return [first, ...entries.filter(([nodeId]) => nodeId !== leaderId)];
  }

  async function call(path, payload, { write = false } = {}) {
    const requestId = write ? randomUUID() : undefined;
    const startedAt = Date.now();
    const deadline = startedAt + timeoutMs;
    let delay = 50;
    let lastError = null;
    let lastReply = null;

    while (Date.now() < deadline) {
      let redirected = false;

      for (const [nodeId, url] of orderedNodes()) {
        const remaining = deadline - Date.now();
        if (remaining <= 0) break;

        const body = write ? { ...payload, requestId } : payload;
        const attemptBudget = Math.max(1, Math.floor(Math.min(attemptTimeoutMs, remaining)));
        let res;
        let reply;

        try {
          res = await fetch(url + path, {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify(body),
            signal: AbortSignal.timeout(attemptBudget),
          });
          reply = await res.json().catch(() => null);
        } catch (err) {
          lastError = err;
          lastReply = null;
          continue;
        }

        if (reply && reply.ok === true) {
          leaderId = nodeId;
          return reply;
        }

        if (res.status === 400 || reply?.error === 'invalid_request') {
          const err = new Error(reply?.message || 'invalid request');
          err.code = 'invalid_request';
          throw err;
        }

        if (reply?.error === 'not_leader') {
          lastReply = reply;
          lastError = null;
          if (reply.leaderId !== null && reply.leaderId !== undefined && reply.leaderId !== nodeId) {
            leaderId = reply.leaderId;
            redirected = true;
            break;
          }
          if (reply.leaderId === null || reply.leaderId === undefined) {
            leaderId = null;
          }
          continue;
        }

        lastReply = reply;
        lastError = null;
      }

      if (redirected) {
        await sleep(Math.min(20, Math.max(0, deadline - Date.now())));
        continue;
      }

      const remaining = deadline - Date.now();
      if (remaining <= 0) break;
      await sleep(Math.min(delay, remaining));
      delay = Math.min(delay * 2, 300);
    }

    const err = new Error(lastReply?.message || lastError?.message || 'no leader available');
    err.code = lastReply?.error || 'unavailable';
    if (lastReply && Object.prototype.hasOwnProperty.call(lastReply, 'leaderId')) {
      err.leaderId = lastReply.leaderId;
    } else {
      err.leaderId = leaderId;
    }
    throw err;
  }

  return {
    async set(key, value) {
      return call('/kv/set', { key, value }, { write: true });
    },

    async get(key) {
      return call('/kv/get', { key });
    },

    async delete(key) {
      return call('/kv/delete', { key }, { write: true });
    },

    getLeaderId() {
      return leaderId;
    },
  };
}

async function main() {
  const [op, ...args] = process.argv.slice(2);
  const usage = [
    'Usage:',
    '  node client.js set <key> <value>',
    '  node client.js get <key>',
    '  node client.js delete <key>',
  ].join('\n');

  if (!op || !['set', 'get', 'delete'].includes(op)) {
    console.error(usage);
    process.exit(1);
  }

  const client = createClient();
  let result;

  if (op === 'set') {
    if (args.length < 2) {
      console.error(usage);
      process.exit(1);
    }
    const [key, rawValue] = args;
    let value;
    try {
      value = JSON.parse(rawValue);
    } catch {
      value = rawValue;
    }
    result = await client.set(key, value);
  } else if (op === 'get') {
    if (args.length !== 1) {
      console.error(usage);
      process.exit(1);
    }
    result = await client.get(args[0]);
  } else {
    if (args.length !== 1) {
      console.error(usage);
      process.exit(1);
    }
    result = await client.delete(args[0]);
  }

  console.log(JSON.stringify(result, null, 2));
}

if (require.main === module) {
  main().catch((err) => {
    console.error(`${err.code || 'error'}: ${err.message}`);
    process.exit(1);
  });
}

module.exports = { createClient };
