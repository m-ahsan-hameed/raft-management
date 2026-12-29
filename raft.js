const config = require('./config');
const { sendRPC } = require('./rpc');
const {
  createClientCommand,
  validateKey,
  applyCommand,
  readValue,
} = require('./kv');

function envNumber(name, fallback) {
  const value = Number(process.env[name]);
  return Number.isFinite(value) && value >= 0 ? value : fallback;
}

const HEARTBEAT_MS = envNumber('RAFT_HEARTBEAT_MS', 500) || 500;
const ELECTION_MIN_MS = envNumber('RAFT_ELECTION_MIN_MS', 1500);
const ELECTION_JITTER_MS = envNumber('RAFT_ELECTION_JITTER_MS', 1500);
const REQUEST_TIMEOUT_MS = envNumber('RAFT_REQUEST_TIMEOUT_MS', 4000) || 4000;

function raftError(code, message) {
  const err = new Error(message);
  err.code = code;
  return err;
}

function notLeaderError(message = 'this node is not the leader') {
  return raftError('not_leader', message);
}

function unavailableError(message = 'the request could not be completed') {
  return raftError('unavailable', message);
}

function createRaft(id, state, options = {}) {
  const peers = Object.keys(config).map(Number).filter((p) => p !== id);
  const majority = Math.floor((peers.length + 1) / 2) + 1;
  const storage = options.storage || null;
  const onFatalError = options.onFatalError || ((err) => {
    console.error(`node ${id} fatal persistence error: ${err.message}`);
    process.exit(1);
  });

  let electionTimer = null;
  let heartbeatTimer = null;
  let leaderId = null;

  // Per-peer replication is serialized so stale replies cannot roll back
  // matchIndex/nextIndex. A trigger arriving while a peer is in flight sets
  // pendingReplication so the loop performs one more round.
  const inFlight = {};
  const pendingReplication = {};
  peers.forEach((peer) => {
    inFlight[peer] = false;
    pendingReplication[peer] = false;
  });

  // A write waiter is resolved only when its log entry is applied.
  const writeWaiters = new Map();
  let readyWaiters = [];
  let appliedWaiters = [];

  const lastIndex = () => state.log.length - 1;

  // Durable Raft state is saved synchronously before any externally visible
  // action that depends on it. A storage failure is fatal: continuing with
  // unpersisted state could violate Raft safety after a crash.
  function persistState() {
    if (!storage) return;
    try {
      storage.save({
        currentTerm: state.currentTerm,
        votedFor: state.votedFor,
        log: state.log,
      });
    } catch (err) {
      onFatalError(err);
      throw err;
    }
  }

  function currentLeaderId() {
    return state.role === 'leader' ? id : leaderId;
  }

  function hasCommittedCurrentTerm() {
    return state.role === 'leader' &&
      state.commitIndex > 0 &&
      state.log[state.commitIndex].term === state.currentTerm;
  }

  // ---------- Request waiters ----------

  function rejectWriteWaiters(err) {
    for (const waiter of writeWaiters.values()) {
      clearTimeout(waiter.timer);
      waiter.reject(err);
    }
    writeWaiters.clear();
  }

  function rejectReadyWaiters(err) {
    for (const waiter of readyWaiters) {
      clearTimeout(waiter.timer);
      waiter.reject(err);
    }
    readyWaiters = [];
  }

  function rejectAppliedWaiters(err) {
    for (const waiter of appliedWaiters) {
      clearTimeout(waiter.timer);
      waiter.reject(err);
    }
    appliedWaiters = [];
  }

  function rejectAllWaiters(err) {
    rejectWriteWaiters(err);
    rejectReadyWaiters(err);
    rejectAppliedWaiters(err);
  }

  function notifyReadyWaiters() {
    if (!hasCommittedCurrentTerm()) return;
    const currentTerm = state.currentTerm;
    for (const waiter of readyWaiters) {
      clearTimeout(waiter.timer);
      if (waiter.term === currentTerm) {
        waiter.resolve();
      } else {
        waiter.reject(notLeaderError('leadership changed while waiting to serve the read'));
      }
    }
    readyWaiters = [];
  }

  function notifyAppliedWaiters() {
    if (appliedWaiters.length === 0) return;
    const remaining = [];
    for (const waiter of appliedWaiters) {
      if (state.lastApplied >= waiter.index) {
        clearTimeout(waiter.timer);
        waiter.resolve();
      } else {
        remaining.push(waiter);
      }
    }
    appliedWaiters = remaining;
  }

  function waitForLeaderReady(term) {
    if (hasCommittedCurrentTerm()) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const waiter = { term, resolve, reject, timer: null };
      waiter.timer = setTimeout(() => {
        readyWaiters = readyWaiters.filter((w) => w !== waiter);
        reject(unavailableError('timed out waiting for the leader to commit an entry in its term'));
      }, REQUEST_TIMEOUT_MS);
      readyWaiters.push(waiter);
    });
  }

  function waitForApplied(index) {
    if (state.lastApplied >= index) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const waiter = { index, resolve, reject, timer: null };
      waiter.timer = setTimeout(() => {
        appliedWaiters = appliedWaiters.filter((w) => w !== waiter);
        reject(unavailableError('timed out waiting for committed state to be applied'));
      }, REQUEST_TIMEOUT_MS);
      appliedWaiters.push(waiter);
    });
  }

  // ---------- Roles and elections ----------

  function resetElectionTimer() {
    clearTimeout(electionTimer);
    const delay = ELECTION_MIN_MS + Math.random() * ELECTION_JITTER_MS;
    electionTimer = setTimeout(startElection, delay);
  }

  function stopHeartbeat() {
    if (heartbeatTimer) {
      clearInterval(heartbeatTimer);
      heartbeatTimer = null;
    }
  }

  function becomeFollower(term) {
    const higherTerm = term > state.currentTerm;
    if (higherTerm) {
      state.currentTerm = term;
      state.votedFor = null;
      leaderId = null;
      // Persist the new term and cleared vote before replying or acting.
      persistState();
    }
    const wasLeader = state.role === 'leader';
    state.role = 'follower';
    stopHeartbeat();
    if (higherTerm || wasLeader) {
      rejectAllWaiters(notLeaderError('leadership changed before the request completed'));
    }
    if (wasLeader) resetElectionTimer();
  }

  async function startElection() {
    if (state.role === 'leader') {
      rejectAllWaiters(notLeaderError('leadership changed before the request completed'));
      stopHeartbeat();
    }

    state.role = 'candidate';
    state.currentTerm += 1;
    state.votedFor = id;
    leaderId = null;
    const term = state.currentTerm;
    let votes = 1;
    persistState(); // term and self-vote must be durable before RequestVote
    console.log(`node ${id} starts election, term ${term}`);
    resetElectionTimer();

    const request = {
      term,
      candidateId: id,
      lastLogIndex: lastIndex(),
      lastLogTerm: state.log[lastIndex()].term,
    };

    peers.forEach(async (peer) => {
      const reply = await sendRPC(config[peer], '/requestVote', request);
      if (!reply) return;
      if (reply.term > state.currentTerm) return becomeFollower(reply.term);
      if (state.role !== 'candidate' || state.currentTerm !== term) return;
      if (reply.voteGranted) {
        votes += 1;
        if (votes >= majority) becomeLeader();
      }
    });
  }

  function becomeLeader() {
    if (state.role !== 'candidate') return;

    state.role = 'leader';
    leaderId = id;
    clearTimeout(electionTimer);
    electionTimer = null;
    stopHeartbeat();

    peers.forEach((peer) => {
      state.nextIndex[peer] = lastIndex() + 1;
      state.matchIndex[peer] = 0;
    });

    console.log(`*** node ${id} is LEADER for term ${state.currentTerm} ***`);

    // A no-op entry from the new term lets the leader safely commit entries
    // from earlier terms and acts as the prerequisite for linearizable reads.
    state.log.push({ term: state.currentTerm, command: { op: 'noop' } });
    persistState(); // append must be durable before it is replicated
    replicate();
    heartbeatTimer = setInterval(replicate, HEARTBEAT_MS);
  }

  // ---------- Replication and commitment ----------

  async function runPeerReplication(peer) {
    try {
      while (state.role === 'leader') {
        pendingReplication[peer] = false;
        const term = state.currentTerm;
        const prevLogIndex = state.nextIndex[peer] - 1;
        const entries = state.log.slice(prevLogIndex + 1);

        console.log(`node ${id} -> node ${peer} appendEntries prev=${prevLogIndex} entries=${entries.length} term=${term}`);
        const reply = await sendRPC(config[peer], '/appendEntries', {
          term,
          leaderId: id,
          prevLogIndex,
          prevLogTerm: state.log[prevLogIndex].term,
          entries,
          leaderCommit: state.commitIndex,
        });

        if (!reply) break;
        if (reply.term > state.currentTerm) {
          becomeFollower(reply.term);
          break;
        }
        if (state.role !== 'leader' || state.currentTerm !== term) break;

        if (reply.success) {
          const matched = prevLogIndex + entries.length;
          if (matched > state.matchIndex[peer]) {
            state.matchIndex[peer] = matched;
            state.nextIndex[peer] = Math.max(state.nextIndex[peer], matched + 1);
          }
          advanceCommit();
        } else {
          // The follower's log differs before prevLogIndex. Back up one entry;
          // the next heartbeat or pending trigger will retry.
          state.nextIndex[peer] = Math.max(1, prevLogIndex);
        }

        if (!pendingReplication[peer]) break;
      }
    } finally {
      inFlight[peer] = false;
    }
  }

  function replicatePeer(peer) {
    if (state.role !== 'leader') return;
    if (inFlight[peer]) {
      pendingReplication[peer] = true;
      return;
    }
    inFlight[peer] = true;
    runPeerReplication(peer).catch((err) => {
      console.error(`node ${id} replication to node ${peer} failed:`, err);
    });
  }

  function replicate() {
    if (state.role !== 'leader') return;
    peers.forEach((peer) => replicatePeer(peer));
  }

  function advanceCommit() {
    for (let n = lastIndex(); n > state.commitIndex; n -= 1) {
      // Only entries from the leader's current term are counted directly.
      if (state.log[n].term !== state.currentTerm) break;
      const copies = 1 + peers.filter((p) => state.matchIndex[p] >= n).length;
      if (copies >= majority) {
        state.commitIndex = n;
        applyCommitted();
        break;
      }
    }
  }

  function applyCommitted() {
    while (state.lastApplied < state.commitIndex) {
      state.lastApplied += 1;
      const entry = state.log[state.lastApplied];
      const result = applyCommand(state, entry.command);
      const label = entry.command && entry.command.op !== 'noop'
        ? `${entry.command.op} ${entry.command.key}`
        : 'noop';
      console.log(`node ${id} applied entry ${state.lastApplied}: ${label}`);

      const waiter = writeWaiters.get(state.lastApplied);
      if (waiter) {
        writeWaiters.delete(state.lastApplied);
        clearTimeout(waiter.timer);
        if (waiter.term === entry.term) {
          waiter.resolve({ index: state.lastApplied, result });
        } else {
          waiter.reject(notLeaderError('log entry was replaced before it was applied'));
        }
      }
    }

    notifyAppliedWaiters();
    notifyReadyWaiters();
  }

  // ---------- Raft RPC handlers ----------

  function handleRequestVote({ term, candidateId, lastLogIndex, lastLogTerm }) {
    if (term > state.currentTerm) becomeFollower(term);

    const myTerm = state.log[lastIndex()].term;
    const upToDate = lastLogTerm > myTerm ||
      (lastLogTerm === myTerm && lastLogIndex >= lastIndex());

    const granted = term === state.currentTerm && upToDate &&
      (state.votedFor === null || state.votedFor === candidateId);

    if (granted) {
      const voteChanged = state.votedFor !== candidateId;
      state.votedFor = candidateId;
      if (voteChanged) persistState(); // vote must be durable before replying
      resetElectionTimer();
    }
    return { term: state.currentTerm, voteGranted: granted };
  }

  function handleAppendEntries(req) {
    const { term, prevLogIndex, prevLogTerm, entries, leaderCommit } = req;
    if (term < state.currentTerm) {
      return { term: state.currentTerm, success: false };
    }

    becomeFollower(term);
    leaderId = req.leaderId;
    resetElectionTimer();

    // The log must match the leader's entry immediately before any new entries.
    if (!state.log[prevLogIndex] || state.log[prevLogIndex].term !== prevLogTerm) {
      return { term: state.currentTerm, success: false };
    }

    let logChanged = false;
    entries.forEach((entry, i) => {
      const index = prevLogIndex + 1 + i;
      if (state.log[index] && state.log[index].term !== entry.term) {
        state.log.length = index; // remove the conflicting entry and everything after it
        logChanged = true;
      }
      if (!state.log[index]) {
        state.log.push(entry);
        logChanged = true;
      }
    });

    // New/truncated entries must be durable before they are applied or acknowledged.
    if (logChanged) persistState();

    const matched = Math.min(leaderCommit, prevLogIndex + entries.length);
    if (matched > state.commitIndex) {
      state.commitIndex = matched;
      applyCommitted();
    }
    return { term: state.currentTerm, success: true };
  }

  // ---------- Client-facing operations ----------

  /**
   * Append a client write and return a Promise that resolves only after the
   * entry has been committed and applied by this leader.
   */
  function submit(command) {
    if (state.role !== 'leader') {
      return Promise.reject(notLeaderError());
    }

    let normalized;
    try {
      if (!command || (command.op !== 'set' && command.op !== 'delete')) {
        throw Object.assign(new Error('unsupported command'), { code: 'invalid_request' });
      }
      normalized = createClientCommand(command.op, command);
    } catch (err) {
      return Promise.reject(err);
    }

    const term = state.currentTerm;
    const index = lastIndex() + 1;
    state.log.push({ term, command: normalized });
    persistState(); // entry must be durable before it is replicated or acknowledged

    const promise = new Promise((resolve, reject) => {
      const waiter = { term, resolve, reject, timer: null };
      waiter.timer = setTimeout(() => {
        if (writeWaiters.get(index) === waiter) {
          writeWaiters.delete(index);
          reject(unavailableError('timed out waiting for the entry to commit'));
        }
      }, REQUEST_TIMEOUT_MS);
      writeWaiters.set(index, waiter);
    });

    replicate();
    return promise;
  }

  /**
   * Confirm leadership with a majority using an empty AppendEntries round.
   * A matching-term reply proves the follower has not moved to a newer term.
   */
  async function confirmLeadership(term) {
    const prevLogIndex = lastIndex();
    const request = {
      term,
      leaderId: id,
      prevLogIndex,
      prevLogTerm: state.log[prevLogIndex].term,
      entries: [],
      leaderCommit: state.commitIndex,
    };

    const replies = await Promise.all(
      peers.map((peer) => sendRPC(config[peer], '/appendEntries', request)),
    );

    if (state.role !== 'leader' || state.currentTerm !== term) return false;

    let acknowledgements = 1; // self
    for (const reply of replies) {
      if (!reply) continue;
      if (reply.term > state.currentTerm) {
        becomeFollower(reply.term);
        return false;
      }
      if (reply.term === term) acknowledgements += 1;
    }
    return acknowledgements >= majority;
  }

  /**
   * Linearizable read barrier (ReadIndex-style):
   * 1. Wait until this leader has committed an entry from its current term.
   * 2. Confirm leadership with a majority.
   * 3. Wait until the state machine has applied through the read index.
   */
  async function get(rawKey) {
    const key = validateKey(rawKey);
    if (state.role !== 'leader') throw notLeaderError();

    const term = state.currentTerm;
    await waitForLeaderReady(term);
    if (state.role !== 'leader' || state.currentTerm !== term) throw notLeaderError();

    const readIndex = state.commitIndex;
    const confirmed = await confirmLeadership(term);
    if (state.role !== 'leader' || state.currentTerm !== term) throw notLeaderError();
    if (!confirmed) {
      throw unavailableError('the leader could not confirm leadership with a majority');
    }

    await waitForApplied(readIndex);
    if (state.role !== 'leader' || state.currentTerm !== term) throw notLeaderError();

    return readValue(state, key);
  }

  function stop() {
    clearTimeout(electionTimer);
    electionTimer = null;
    stopHeartbeat();
    rejectAllWaiters(unavailableError('node stopped'));
  }

  function getStatus() {
    return {
      id,
      role: state.role,
      term: state.currentTerm,
      votedFor: state.votedFor,
      leaderId: currentLeaderId(),
      commitIndex: state.commitIndex,
      lastApplied: state.lastApplied,
      logLength: lastIndex(),
      ready: hasCommittedCurrentTerm() && state.lastApplied >= state.commitIndex,
    };
  }

  return {
    resetElectionTimer,
    handleRequestVote,
    handleAppendEntries,
    submit,
    get,
    getLeaderId: currentLeaderId,
    getStatus,
    stop,
  };
}

module.exports = { createRaft };
