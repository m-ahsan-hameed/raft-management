const fs = require('fs');
const path = require('path');
const { validateLogCommand } = require('./kv');

const STATE_VERSION = 1;
const STATE_FILE_NAME = 'raft-state.json';
const DEFAULT_DATA_ROOT = path.join(__dirname, 'data');

class StorageError extends Error {
  constructor(message, cause) {
    super(message);
    this.name = 'StorageError';
    this.code = 'storage_error';
    if (cause) this.cause = cause;
  }
}

function isPlainObject(value) {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function resolveDataDir(id, dataRoot = process.env.RAFT_DATA_DIR || DEFAULT_DATA_ROOT) {
  return path.resolve(String(dataRoot), `node-${id}`);
}

function invalidState(message) {
  return new StorageError(`invalid Raft state: ${message}`);
}

/**
 * Validate and normalize a persisted Raft snapshot. Only currentTerm,
 * votedFor, and log are durable Raft state.
 */
function validatePersistedState(raw) {
  if (!isPlainObject(raw)) throw invalidState('top-level value must be an object');
  if (raw.version !== STATE_VERSION) {
    throw invalidState(`unsupported version ${JSON.stringify(raw.version)}`);
  }

  if (!Number.isInteger(raw.currentTerm) || raw.currentTerm < 0) {
    throw invalidState('currentTerm must be a non-negative integer');
  }

  if (raw.votedFor !== null &&
      (!Number.isInteger(raw.votedFor) || raw.votedFor <= 0)) {
    throw invalidState('votedFor must be null or a positive integer');
  }

  if (!Array.isArray(raw.log) || raw.log.length === 0) {
    throw invalidState('log must be a non-empty array');
  }

  const log = [];
  let previousTerm = 0;

  raw.log.forEach((entry, index) => {
    if (!isPlainObject(entry)) {
      throw invalidState(`log[${index}] must be an object`);
    }
    if (!Number.isInteger(entry.term) || entry.term < 0) {
      throw invalidState(`log[${index}].term must be a non-negative integer`);
    }

    if (index === 0) {
      if (entry.term !== 0 || entry.command !== null) {
        throw invalidState('log[0] must be the sentinel {term: 0, command: null}');
      }
      log.push({ term: 0, command: null });
      return;
    }

    if (entry.term < 1) {
      throw invalidState(`log[${index}].term must be positive`);
    }
    if (entry.term < previousTerm) {
      throw invalidState(`log[${index}].term must not decrease`);
    }

    let command;
    try {
      command = validateLogCommand(entry.command);
    } catch (err) {
      throw invalidState(`log[${index}].command is invalid: ${err.message}`);
    }

    previousTerm = entry.term;
    log.push({ term: entry.term, command });
  });

  const lastLogTerm = log[log.length - 1].term;
  if (raw.currentTerm < lastLogTerm) {
    throw invalidState('currentTerm must be at least the last log term');
  }

  return {
    version: STATE_VERSION,
    currentTerm: raw.currentTerm,
    votedFor: raw.votedFor,
    log,
  };
}

function createFileStorage(dataDir) {
  const resolvedDir = path.resolve(dataDir);
  const statePath = path.join(resolvedDir, STATE_FILE_NAME);
  const tempPath = path.join(resolvedDir, `${STATE_FILE_NAME}.tmp`);

  function load() {
    let text;
    try {
      text = fs.readFileSync(statePath, 'utf8');
    } catch (err) {
      if (err.code === 'ENOENT') return null;
      throw new StorageError(`failed to read Raft state at ${statePath}: ${err.message}`, err);
    }

    let raw;
    try {
      raw = JSON.parse(text);
    } catch (err) {
      throw new StorageError(`corrupt Raft state at ${statePath}: invalid JSON (${err.message})`, err);
    }

    try {
      return validatePersistedState(raw);
    } catch (err) {
      throw new StorageError(`corrupt Raft state at ${statePath}: ${err.message}`, err);
    }
  }

  function save(snapshot) {
    let normalized;
    try {
      normalized = validatePersistedState({
        version: STATE_VERSION,
        currentTerm: snapshot.currentTerm,
        votedFor: snapshot.votedFor,
        log: snapshot.log,
      });
    } catch (err) {
      throw new StorageError(`refusing to save invalid Raft state: ${err.message}`, err);
    }

    const serialized = `${JSON.stringify(normalized)}\n`;
    let fd = null;

    try {
      fs.mkdirSync(resolvedDir, { recursive: true });

      fd = fs.openSync(tempPath, 'w');
      fs.writeFileSync(fd, serialized, 'utf8');
      fs.fsyncSync(fd);
      fs.closeSync(fd);
      fd = null;

      fs.renameSync(tempPath, statePath);
    } catch (err) {
      if (fd !== null) {
        try { fs.closeSync(fd); } catch { /* ignore cleanup errors */ }
      }
      try { fs.unlinkSync(tempPath); } catch { /* ignore cleanup errors */ }
      throw new StorageError(`failed to persist Raft state at ${statePath}: ${err.message}`, err);
    }

    // Directory fsync is best-effort; Windows does not support fsync on directories.
    try {
      const dirFd = fs.openSync(resolvedDir, 'r');
      try {
        fs.fsyncSync(dirFd);
      } finally {
        fs.closeSync(dirFd);
      }
    } catch {
      // The file itself was already fsynced and atomically renamed.
    }
  }

  return {
    dataDir: resolvedDir,
    filePath: statePath,
    load,
    save,
  };
}

module.exports = {
  StorageError,
  STATE_VERSION,
  STATE_FILE_NAME,
  DEFAULT_DATA_ROOT,
  resolveDataDir,
  validatePersistedState,
  createFileStorage,
};
