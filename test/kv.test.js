const test = require('node:test');
const assert = require('node:assert/strict');
const { createState } = require('../state');
const {
  createClientCommand,
  validateGetBody,
  validateLogCommand,
  applyCommand,
  readValue,
} = require('../kv');

test('set, overwrite, get, and delete behave deterministically', () => {
  const state = createState();

  let result = applyCommand(state, createClientCommand('set', { key: 'a', value: { n: 1 } }));
  assert.deepEqual(result, { op: 'set' });
  assert.deepEqual(readValue(state, 'a'), { found: true, value: { n: 1 } });

  // Reads return a copy, so callers cannot mutate replicated state.
  const copy = readValue(state, 'a');
  copy.value.n = 99;
  assert.deepEqual(readValue(state, 'a'), { found: true, value: { n: 1 } });

  applyCommand(state, createClientCommand('set', { key: 'a', value: null }));
  assert.deepEqual(readValue(state, 'a'), { found: true, value: null });

  result = applyCommand(state, createClientCommand('delete', { key: 'a' }));
  assert.deepEqual(result, { op: 'delete', deleted: true });
  assert.deepEqual(readValue(state, 'a'), { found: false });

  result = applyCommand(state, createClientCommand('delete', { key: 'a' }));
  assert.deepEqual(result, { op: 'delete', deleted: false });
});

test('noop entries do not change KV state', () => {
  const state = createState();
  assert.deepEqual(applyCommand(state, { op: 'noop' }), { op: 'noop' });
  assert.equal(state.kv.size, 0);
  assert.equal(state.appliedRequests.size, 0);
});

test('requestId makes set and delete idempotent', () => {
  const state = createState();

  applyCommand(state, createClientCommand('set', {
    key: 'k', value: 'first', requestId: 'req-set',
  }));
  const duplicateSet = applyCommand(state, createClientCommand('set', {
    key: 'k', value: 'second', requestId: 'req-set',
  }));
  assert.deepEqual(duplicateSet, { op: 'set', duplicate: true });
  assert.deepEqual(readValue(state, 'k'), { found: true, value: 'first' });

  const firstDelete = applyCommand(state, createClientCommand('delete', {
    key: 'k', requestId: 'req-delete',
  }));
  assert.deepEqual(firstDelete, { op: 'delete', deleted: true });

  const duplicateDelete = applyCommand(state, createClientCommand('delete', {
    key: 'k', requestId: 'req-delete',
  }));
  assert.deepEqual(duplicateDelete, { op: 'delete', deleted: true, duplicate: true });

  const newDelete = applyCommand(state, createClientCommand('delete', {
    key: 'k', requestId: 'req-delete-2',
  }));
  assert.deepEqual(newDelete, { op: 'delete', deleted: false });
});

test('input validation rejects malformed keys, values, and requestIds', () => {
  assert.throws(() => createClientCommand('set', { key: '', value: 1 }), { code: 'invalid_request' });
  assert.throws(() => createClientCommand('set', { key: 'a' }), { code: 'invalid_request' });
  assert.throws(() => createClientCommand('set', { key: 'a', value: Number.NaN }), { code: 'invalid_request' });
  assert.throws(() => createClientCommand('set', { key: 'a', value: 1n }), { code: 'invalid_request' });
  assert.throws(() => createClientCommand('set', { key: 'a', value: 1, requestId: '' }), { code: 'invalid_request' });
  assert.throws(() => createClientCommand('noop', {}), { code: 'invalid_request' });
  assert.throws(() => validateGetBody({ key: 5 }), { code: 'invalid_request' });
  assert.throws(() => validateLogCommand({ op: 'get', key: 'a' }), { code: 'invalid_request' });

  const circular = {};
  circular.self = circular;
  assert.throws(() => createClientCommand('set', { key: 'a', value: circular }), { code: 'invalid_request' });
});

test('keys like __proto__ are stored safely as map entries', () => {
  const state = createState();
  applyCommand(state, createClientCommand('set', { key: '__proto__', value: { ok: true } }));
  assert.deepEqual(readValue(state, '__proto__'), { found: true, value: { ok: true } });
  assert.equal(Object.prototype.ok, undefined);
});
