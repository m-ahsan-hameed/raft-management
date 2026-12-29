function createState(){
    return {
        currentTerm: 0,
        votedFor: null,
        log: [{ term:0, command:null}],
        
        role: "follower",
        commitIndex:0,
        lastApplied:0,

        nextIndex:{},
        matchIndex:{}
    };
}

module.exports = {createState}