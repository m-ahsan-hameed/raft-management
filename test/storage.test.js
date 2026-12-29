const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {
  createFileStorage,
  validatePersistedState,
  STATE_FILE_NAME,
} = require('../storage');

function makeTempDir(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'raft-kv-storage-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 }));
  return dir;
}

function validState() {
  return {
    version: 1,
    currentTerm: 3,
    votedFor: 2,
    log: [
      { term: 0, command: null },
      { term: 1, command: { op: 'noop' } },
      { term: 3, command: { op: 'set', key: 'a', value: { x: 1 }, requestId: 'r1' } },
      { term: 3, command: { op: 'delete', key: 'b', requestId: 'r2' } },
    ],
  };
}

test('loading a missing state file returns null', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(path.join(dir, 'node-1'));
  assert.equal(storage.load(), null);
  assert.equal(storage.filePath, path.join(dir, 'node-1', STATE_FILE_NAME));
});

test('save and load round-trip term, vote, and full log', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(dir);
  const snapshot = {
    currentTerm: 3,
    votedFor: 2,
    log: validState().log,
  };

  storage.save(snapshot);
  assert.equal(fs.existsSync(storage.filePath), true);
  assert.equal(fs.existsSync(`${storage.filePath}.tmp`), false);

  const loaded = storage.load();
  assert.deepEqual(loaded, {
    version: 1,
    currentTerm: 3,
    votedFor: 2,
    log: [
      { term: 0, command: null },
      { term: 1, command: { op: 'noop' } },
      { term: 3, command: { op: 'set', key: 'a', value: { x: 1 }, requestId: 'r1' } },
      { term: 3, command: { op: 'delete', key: 'b', requestId: 'r2' } },
    ],
  });
});

test('later saves atomically replace the previous snapshot', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(dir);

  storage.save({
    currentTerm: 1,
    votedFor: 1,
    log: [
      { term: 0, command: null },
      { term: 1, command: { op: 'noop' } },
    ],
  });

  storage.save({
    currentTerm: 4,
    votedFor: null,
    log: [
      { term: 0, command: null },
      { term: 4, command: { op: 'noop' } },
      { term: 4, command: { op: 'delete', key: 'gone' } },
    ],
  });

  const loaded = storage.load();
  assert.equal(loaded.currentTerm, 4);
  assert.equal(loaded.votedFor, null);
  assert.equal(loaded.log.length, 3);
  assert.deepEqual(loaded.log[2], { term: 4, command: { op: 'delete', key: 'gone' } });
});

test('a leftover temp file is ignored and overwritten by the next save', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(dir);
  storage.save({
    currentTerm: 1,
    votedFor: null,
    log: [{ term: 0, command: null }, { term: 1, command: { op: 'noop' } }],
  });

  fs.writeFileSync(`${storage.filePath}.tmp`, 'partial garbage');
  assert.equal(storage.load().currentTerm, 1);

  storage.save({
    currentTerm: 2,
    votedFor: 3,
    log: [{ term: 0, command: null }, { term: 2, command: { op: 'noop' } }],
  });
  assert.equal(storage.load().currentTerm, 2);
  assert.equal(fs.existsSync(`${storage.filePath}.tmp`), false);
});

test('corrupt JSON fails loudly and includes the state path', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(dir);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(storage.filePath, '{"version":1,');

  assert.throws(
    () => storage.load(),
    (err) => err.code === 'storage_error' &&
      err.message.includes('corrupt Raft state') &&
      err.message.includes(storage.filePath),
  );
});

test('invalid persisted states are rejected', () => {
  const cases = [
    ['not an object', null],
    ['wrong version', { ...validState(), version: 2 }],
    ['negative term', { ...validState(), currentTerm: -1 }],
    ['string term', { ...validState(), currentTerm: '3' }],
    ['invalid votedFor', { ...validState(), votedFor: 0 }],
    ['string votedFor', { ...validState(), votedFor: '2' }],
    ['empty log', { ...validState(), log: [] }],
    ['bad sentinel command', { ...validState(), log: [{ term: 0, command: { op: 'noop' } }] }],
    ['bad sentinel term', { ...validState(), log: [{ term: 1, command: null }] }],
    ['zero term entry', {
      ...validState(),
      log: [{ term: 0, command: null }, { term: 0, command: { op: 'noop' } }],
    }],
    ['decreasing log terms', {
      ...validState(),
      currentTerm: 5,
      log: [
        { term: 0, command: null },
        { term: 3, command: { op: 'noop' } },
        { term: 2, command: { op: 'noop' } },
      ],
    }],
    ['term below log term', {
      ...validState(),
      currentTerm: 2,
    }],
    ['unknown command', {
      ...validState(),
      log: [{ term: 0, command: null }, { term: 1, command: { op: 'get', key: 'a' } }],
    }],
    ['set missing value', {
      ...validState(),
      log: [{ term: 0, command: null }, { term: 1, command: { op: 'set', key: 'a' } }],
    }],
  ];

  for (const [label, state] of cases) {
    assert.throws(
      () => validatePersistedState(state),
      (err) => err.code === 'storage_error',
      label,
    );
  }
});

test('saving invalid state is refused without touching the existing file', (t) => {
  const dir = makeTempDir(t);
  const storage = createFileStorage(dir);
  storage.save({
    currentTerm: 1,
    votedFor: null,
    log: [{ term: 0, command: null }, { term: 1, command: { op: 'noop' } }],
  });

  assert.throws(
    () => storage.save({
      currentTerm: 0,
      votedFor: null,
      log: [{ term: 0, command: null }, { term: 1, command: { op: 'bogus' } }],
    }),
    { code: 'storage_error' },
  );

  const loaded = storage.load();
  assert.equal(loaded.currentTerm, 1);
  assert.equal(loaded.log.length, 2);
});
