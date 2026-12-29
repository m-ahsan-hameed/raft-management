const DEFAULT_TIMEOUT_MS = 500;

function getRpcTimeout() {
  const configured = Number(process.env.RAFT_RPC_TIMEOUT_MS);
  return Number.isFinite(configured) && configured > 0
    ? Math.floor(configured)
    : DEFAULT_TIMEOUT_MS;
}

async function sendRPC(url, path, body) {
  try {
    const res = await fetch(url + path, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(getRpcTimeout()),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch (err) {
    console.log('RPC error:', err.message, err.cause?.code);
    return null;
  }
}

module.exports = { sendRPC };
