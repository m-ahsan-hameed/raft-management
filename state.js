function createState(persisted = null) {
  const state = {
    currentTerm: 0,
    votedFor: null,
    log: [{ term: 0, command: null }],

    role: 'follower',
    commitIndex: 0,
    lastApplied: 0,

    nextIndex: {},
    matchIndex: {},

    // Replicated state machine. These are rebuilt by replaying the
    // committed log on startup, not loaded from disk directly.
    kv: new Map(),
    appliedRequests: new Map(),
  };

  if (persisted) {
    state.currentTerm = persisted.currentTerm;
    state.votedFor = persisted.votedFor;
    state.log = persisted.log.map((entry) => ({
      term: entry.term,
      command: entry.command === null ? null : structuredClone(entry.command),
    }));
  }

  return state;
}

module.exports = { createState };
