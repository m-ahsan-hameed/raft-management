const http = require('http');
const config = require('./config');
const { createState }= require('./state');
const {sendRPC} = require('./rpc');
const {createRaft} = require('./raft');

const id = Number(process.argv[2]);
const state = createState();
const raft = createRaft(id, state)

const server = http.createServer((req, res) =>{
    let data = '';
    req.on('data', chunk=> (data +=chunk));
    req.on('end', ()=>{
      try{
          console.log(`node ${id} got ${req.url}: ${data}`);
        const body = JSON.parse(data);
        let reply;
        if(req.url == '/requestVote'){
            reply = raft.handleRequestVote(body);
        } else if(req.url == '/appendEntries'){
            reply = raft.handleAppendEntries(body);
        }
         else if (req.url === '/command') {
        reply = raft.submit(JSON.parse(data).command);
      }
        else{
            res.statusCode = 404;
            reply = {error: 'unknown Path'};
        }
        res.end(JSON.stringify(reply));
      } catch(err){
        res.statusCode = 400;
        res.end(JSON.stringify({error: err.message}));
      }
    });
});

server.listen(new URL(config[id]).port, () => {
  console.log(`node ${id} listening`);
  raft.resetElectionTimer();
});
