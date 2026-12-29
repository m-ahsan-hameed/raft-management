const config = require('./config');
const { sendRPC } = require('./rpc');

function createRaft(id, state) {
  const peers = Object.keys(config).map(Number).filter(p => p !== id);
  const majority = Math.floor((peers.length + 1) / 2) + 1; // 2 of 3
  let electionTimer;
  let heartbeatTimer;
  let leaderId = null;

  const lastIndex = () => state.log.length - 1;

  function resetElectionTimer() {
    clearTimeout(electionTimer);
    electionTimer = setTimeout(startElection, 1500 + Math.random() * 1500);
  }

  function becomeFollower(term) {
    if (term > state.currentTerm) {
      state.currentTerm = term;
      state.votedFor = null;
      leaderId = null;
    }
    const wasLeader = state.role === 'leader';
    state.role = 'follower';
    clearInterval(heartbeatTimer);
    if (wasLeader) resetElectionTimer();
  }

  async function startElection() {
    state.role = 'candidate';
    state.currentTerm += 1;
    state.votedFor = id;
    leaderId = null;
    const term = state.currentTerm;
    let votes = 1;
    console.log(`node ${id} starts election, term ${term}`);
    resetElectionTimer();

    const request = {
      term,
      candidateId: id,
      lastLogIndex: lastIndex(),
      lastLogTerm: state.log[lastIndex()].term,
    };

    peers.forEach(async peer => {
      const reply = await sendRPC(config[peer], '/requestVote', request);
      if (!reply) return;
      if (reply.term > state.currentTerm) return becomeFollower(reply.term);
      if (state.role !== 'candidate' || state.currentTerm !== term) return;
      if (reply.voteGranted && ++votes >= majority) becomeLeader();
    });
  }

  function becomeLeader() {
    state.role = 'leader';
    leaderId = id;
    clearTimeout(electionTimer);
    // assume followers are up to date; step back later if they are not
    peers.forEach(peer => {
      state.nextIndex[peer] = state.log.length;
      state.matchIndex[peer] = 0;
    });
    console.log(`*** node ${id} is LEADER for term ${state.currentTerm} ***`);
    replicate();
    heartbeatTimer = setInterval(replicate, 500);
  }

  // Sends new entries to each follower. With no new entries, it is a heartbeat.
  function replicate() {
    const term = state.currentTerm;
    peers.forEach(async peer => {
      const prevLogIndex = state.nextIndex[peer] - 1;
      const entries = state.log.slice(prevLogIndex + 1);
      const reply = await sendRPC(config[peer], '/appendEntries', {
        term,
        leaderId: id,
        prevLogIndex,
        prevLogTerm: state.log[prevLogIndex].term,
        entries,
        leaderCommit: state.commitIndex,
      });
      if (!reply) return;
      if (reply.term > state.currentTerm) return becomeFollower(reply.term);
      if (state.role !== 'leader' || state.currentTerm !== term) return;

      if (reply.success) {
        state.matchIndex[peer] = prevLogIndex + entries.length;
        state.nextIndex[peer] = state.matchIndex[peer] + 1;
        advanceCommit();
      } else {
        // follower's log differs: go back one entry and retry next time
        state.nextIndex[peer] = Math.max(1, prevLogIndex);
      }
    });
  }

  // An entry is committed once a majority has it
  function advanceCommit() {
    for (let n = lastIndex(); n > state.commitIndex; n--) {
      // a leader only counts copies for entries from its own term
      if (state.log[n].term !== state.currentTerm) break;
      const copies = 1 + peers.filter(p => state.matchIndex[p] >= n).length;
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
      const { command } = state.log[state.lastApplied];
      console.log(`node ${id} applied entry ${state.lastApplied}: ${command}`);
    }
  }

  function handleRequestVote({ term, candidateId, lastLogIndex, lastLogTerm }) {
    if (term > state.currentTerm) becomeFollower(term);

    const myTerm = state.log[lastIndex()].term;
    const upToDate = lastLogTerm > myTerm ||
      (lastLogTerm === myTerm && lastLogIndex >= lastIndex());

    const granted = term === state.currentTerm && upToDate &&
      (state.votedFor === null || state.votedFor === candidateId);

    if (granted) {
      state.votedFor = candidateId;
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

    // My log must match the leader's just before the new entries
    if (!state.log[prevLogIndex] || state.log[prevLogIndex].term !== prevLogTerm) {
      return { term: state.currentTerm, success: false };
    }

    entries.forEach((entry, i) => {
      const index = prevLogIndex + 1 + i;
      if (state.log[index] && state.log[index].term !== entry.term) {
        state.log.length = index; // delete the conflicting entry and all after it
      }
      if (!state.log[index]) state.log.push(entry);
    });

    const matched = Math.min(leaderCommit, prevLogIndex + entries.length);
    if (matched > state.commitIndex) {
      state.commitIndex = matched;
      applyCommitted();
    }
    return { term: state.currentTerm, success: true };
  }

  // A client asks the leader to store a command
  function submit(command) {
    if (state.role !== 'leader') return { success: false, leaderId };
    state.log.push({ term: state.currentTerm, command });
    const index = lastIndex();
    replicate();
    return { success: true, index };
  }

  return { resetElectionTimer, handleRequestVote, handleAppendEntries, submit };
}

module.exports = { createRaft };