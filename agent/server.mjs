import http from 'node:http';
import { randomUUID } from 'node:crypto';
import { Agent } from '@earendil-works/pi-agent-core';
import { streamSimple } from '@earendil-works/pi-ai/api/openai-completions';
import { Counter, Histogram, register } from 'prom-client';

const model = {
  id: 'deepseek-flash', name: 'DeepSeek Flash', provider: 'gateway', api: 'openai-completions',
  baseUrl: process.env.GATEWAY_BASE_URL + '/v1', input: ['text'], reasoning: false,
  contextWindow: 1048576, maxTokens: 2048,
  cost: {input: 0, output: 0, cacheRead: 0, cacheWrite: 0},
  compat: {supportsDeveloperRole: false, supportsStore: false, maxTokensField: 'max_tokens'}
};
const runs = new Counter({name: 'agent_runs_total', help: 'Finished PI runs', labelNames: ['status','tenant']});
const duration = new Histogram({name: 'agent_run_duration_ms', help: 'PI run duration in milliseconds',
  buckets: [100,500,1000,3000,10000,30000,90000]});

async function run(input, tenant) {
  const run_id = randomUUID();
  const started = performance.now();
  const agent = new Agent({
    initialState: {model, systemPrompt: '请简明回答用户的问题。'},
    streamFn: (model, context, options) => streamSimple(model, context, {...options, maxTokens: 2048}),
    getApiKey: () => process.env.GATEWAY_API_KEY
  });
  const timer = setTimeout(() => agent.abort(), 90000);
  let status = 'failed';
  try {
    await agent.prompt(input);
    const reply = agent.state.messages.at(-1);
    if (reply?.role !== 'assistant' || reply.stopReason !== 'stop') throw Error('incomplete reply');
    const output = reply.content.filter(part => part.type === 'text').map(part => part.text).join('').trim();
    if (!output) throw Error('empty reply');
    status = 'completed';
    return {run_id, status, output};
  } catch {
    return {run_id, status, output: ''};
  } finally {
    clearTimeout(timer);
    duration.observe(performance.now() - started);
    runs.inc({status, tenant});
  }
}

function json(res, code, body) {
  res.writeHead(code, {'Content-Type':'application/json; charset=utf-8'});
  res.end(JSON.stringify(body));
}

http.createServer(async (req, res) => {
  if (req.method === 'GET' && req.url === '/health') return json(res, 200, {status:'ok'});
  if (req.method === 'GET' && req.url === '/metrics') {
    res.writeHead(200, {'Content-Type':register.contentType});
    return res.end(await register.metrics());
  }
  if (req.method !== 'POST' || req.url !== '/v1/runs') return json(res, 404, {error:'not found'});
  try {
    const chunks = [];
    let bytes = 0;
    for await (const chunk of req) {
      bytes += chunk.length;
      if (bytes > 32768) return json(res, 413, {error:'body too large'});
      chunks.push(chunk);
    }
    const {input,tenant} = JSON.parse(Buffer.concat(chunks).toString());
    if (typeof input !== 'string' || !input.trim() || typeof tenant !== 'string' || !/^[\w.-]{1,64}$/.test(tenant))
      return json(res, 400, {error:'invalid input or tenant'});
    const result = await run(input, tenant);
    json(res, result.status === 'completed' ? 200 : 502, result);
  } catch {
    json(res, 400, {error:'invalid request'});
  }
}).listen(8080, '0.0.0.0');
