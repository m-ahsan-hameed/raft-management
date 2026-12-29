async function sendRPC(url, path, body){
try{
    const res = await fetch(url + path, {
        method: 'POST',
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(500),
    });
    return await res.json();
} catch (err){
      console.log('RPC error:', err.message, err.cause?.code);
    return null;  
}
}

module.exports = {sendRPC}