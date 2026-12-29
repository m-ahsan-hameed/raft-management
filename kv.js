class ValidationError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ValidationError';
    this.code = 'invalid_request';
  }
}

function isPlainObject(value) {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function assertJsonValue(value, seen = new Set(), depth = 0) {
  if (depth > 100) throw new ValidationError('value is nested too deeply');
  if (value === null) return;

  const type = typeof value;
  if (type === 'string' || type === 'boolean') return;
  if (type === 'number') {
    if (!Number.isFinite(value)) throw new ValidationError('value must contain only finite numbers');
    return;
  }
  if (type !== 'object') throw new ValidationError('value must be JSON-serializable');

  if (seen.has(value)) throw new ValidationError('value must not contain circular references');
  seen.add(value);

  if (Array.isArray(value)) {
    for (const item of value) assertJsonValue(item, seen, depth + 1);
  } else {
    if (!isPlainObject(value)) throw new ValidationError('value must contain only plain JSON objects');
    for (const key of Object.keys(value)) assertJsonValue(value[key], seen, depth + 1);
  }

  seen.delete(value);
}

function cloneJsonValue(value) {
  assertJsonValue(value);
  return JSON.parse(JSON.stringify(value));
}

function validateKey(key) {
  if (typeof key !== 'string' || key.length === 0) {
    throw new ValidationError('key must be a non-empty string');
  }
  return key;
}

function validateRequestId(requestId) {
  if (requestId === undefined) return undefined;
  if (typeof requestId !== 'string' || requestId.length === 0 || requestId.length > 256) {
    throw new ValidationError('requestId must be a non-empty string of at most 256 characters');
  }
  return requestId;
}

/**
 * Validate and normalize a client request body into a Raft log command.
 * `op` is supplied by the server route rather than trusted from the body.
 */
function createClientCommand(op, body) {
  if (op !== 'set' && op !== 'delete') {
    throw new ValidationError('unsupported operation');
  }
  if (!isPlainObject(body)) {
    throw new ValidationError('request body must be a JSON object');
  }

  const command = { op, key: validateKey(body.key) };
  const requestId = validateRequestId(body.requestId);
  if (requestId !== undefined) command.requestId = requestId;

  if (op === 'set') {
    if (!Object.prototype.hasOwnProperty.call(body, 'value')) {
      throw new ValidationError('set requires a value');
    }
    command.value = cloneJsonValue(body.value);
  }

  return command;
}

function validateGetBody(body) {
  if (!isPlainObject(body)) {
    throw new ValidationError('request body must be a JSON object');
  }
  return { key: validateKey(body.key) };
}

/**
 * Validate a command read from the Raft log. This is used defensively by the
 * state machine so an invalid entry can never partially mutate KV state.
 */
function validateLogCommand(command) {
  if (!isPlainObject(command)) throw new ValidationError('command must be an object');
  if (command.op === 'noop') return { op: 'noop' };
  if (command.op !== 'set' && command.op !== 'delete') {
    throw new ValidationError(`unknown command op: ${String(command.op)}`);
  }

  const normalized = { op: command.op, key: validateKey(command.key) };
  const requestId = validateRequestId(command.requestId);
  if (requestId !== undefined) normalized.requestId = requestId;
  if (command.op === 'set') {
    if (!Object.prototype.hasOwnProperty.call(command, 'value')) {
      throw new ValidationError('set requires a value');
    }
    normalized.value = cloneJsonValue(command.value);
  }
  return normalized;
}

/**
 * Apply one committed log entry to the replicated KV state. Results depend
 * only on the current state and the command, so every replica computes the
 * same map contents and the same cached result for a requestId.
 */
function applyCommand(state, rawCommand) {
  const command = validateLogCommand(rawCommand);
  if (command.op === 'noop') return { op: 'noop' };

  if (command.requestId !== undefined && state.appliedRequests.has(command.requestId)) {
    const cached = state.appliedRequests.get(command.requestId);
    return { ...cached, duplicate: true };
  }

  let result;
  if (command.op === 'set') {
    state.kv.set(command.key, cloneJsonValue(command.value));
    result = { op: 'set' };
  } else {
    const deleted = state.kv.delete(command.key);
    result = { op: 'delete', deleted };
  }

  if (command.requestId !== undefined) {
    state.appliedRequests.set(command.requestId, { ...result });
  }
  return result;
}

function readValue(state, key) {
  if (!state.kv.has(key)) return { found: false };
  return { found: true, value: structuredClone(state.kv.get(key)) };
}

module.exports = {
  ValidationError,
  createClientCommand,
  validateGetBody,
  validateKey,
  validateLogCommand,
  applyCommand,
  readValue,
  cloneJsonValue,
};
