const http = require('http');
const config = require('./config');
const { createState } = require('./state');
const { createRaft } = require('./raft');
const { createClientCommand, validateGetBody } = require('./kv');
const { createFileStorage, resolveDataDir } = require('./storage');

const id = Number(process.argv[2]);
if (!Number.isInteger(id) || !config[id]) {
  console.error(`Usage: node server.js <nodeId> (valid ids: ${Object.keys(config).join(', ')})`);
  process.exit(1);
}

let storage;
let savedState = null;
try {
  storage = createFileStorage(resolveDataDir(id));
  savedState = storage.load();
} catch (err) {
  console.error(`node ${id} failed to load persisted state: ${err.message}`);
  process.exit(1);
}

const state = createState(savedState);
const raft = createRaft(id, state, { storage });

function sendJson(res, statusCode, payload) {
  res.statusCode = statusCode;
  res.setHeader('content-type', 'application/json');
  res.end(JSON.stringify(payload));
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let data = '';
    req.on('data', (chunk) => {
      data += chunk;
    });
    req.on('end', () => resolve(data));
    req.on('error', reject);
  });
}

function sendError(res, err) {
  if (err instanceof SyntaxError) {
    return sendJson(res, 400, { ok: false, error: 'invalid_request', message: 'request body must be valid JSON' });
  }
  if (err.code === 'invalid_request') {
    return sendJson(res, 400, { ok: false, error: 'invalid_request', message: err.message });
  }
  if (err.code === 'not_leader') {
    return sendJson(res, 409, {
      ok: false,
      error: 'not_leader',
      leaderId: raft.getLeaderId(),
      message: err.message,
    });
  }
  if (err.code === 'unavailable') {
    return sendJson(res, 503, {
      ok: false,
      error: 'unavailable',
      leaderId: raft.getLeaderId(),
      message: err.message,
    });
  }
  console.error(`node ${id} request failed:`, err);
  return sendJson(res, 500, { ok: false, error: 'internal_error', message: err.message });
}

async function route(req, res, body) {
  const method = req.method;
  const path = req.url;

  // Internal Raft RPCs
  if (method === 'POST' && path === '/requestVote') {
    return sendJson(res, 200, raft.handleRequestVote(body));
  }
  if (method === 'POST' && path === '/appendEntries') {
    return sendJson(res, 200, raft.handleAppendEntries(body));
  }

  // Diagnostics
  if (method === 'GET' && path === '/status') {
    return sendJson(res, 200, raft.getStatus());
  }

  // Client KV API (leader only)
  if (method === 'POST' && path === '/kv/set') {
    const command = createClientCommand('set', body);
    const { index } = await raft.submit(command);
    return sendJson(res, 200, { ok: true, index });
  }

  if (method === 'POST' && path === '/kv/get') {
    const { key } = validateGetBody(body);
    const result = await raft.get(key);
    return sendJson(res, 200, { ok: true, ...result });
  }

  if (method === 'POST' && path === '/kv/delete') {
    const command = createClientCommand('delete', body);
    const { index, result } = await raft.submit(command);
    return sendJson(res, 200, { ok: true, index, deleted: result.deleted });
  }

  return sendJson(res, 404, { ok: false, error: 'not_found', message: 'unknown path' });
}

const server = http.createServer(async (req, res) => {
  try {
    const raw = await readBody(req);
    let body = {};
    if (raw.trim().length > 0) {
      body = JSON.parse(raw);
    }
    console.log(`node ${id} got ${req.method} ${req.url}`);
    await route(req, res, body);
  } catch (err) {
    sendError(res, err);
  }
});

server.on('error', (err) => {
  console.error(`node ${id} server error:`, err.message);
  process.exit(1);
});

server.listen(new URL(config[id]).port, () => {
  console.log(`node ${id} listening at ${config[id]} (data: ${storage.filePath})`);
  raft.resetElectionTimer();
});
