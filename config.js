const defaultConfig = {
  1: 'http://localhost:5001',
  2: 'http://localhost:5002',
  3: 'http://localhost:5003',
};

let config = defaultConfig;
if (process.env.RAFT_CONFIG) {
  config = JSON.parse(process.env.RAFT_CONFIG);
}

module.exports = config;
