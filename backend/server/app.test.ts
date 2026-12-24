import test from 'node:test';
import assert from 'node:assert/strict';
import type { PrismaClient } from '@prisma/client';
import { createApp } from './app.js';

test('liveness works before database bootstrap while readiness reports database failure', async () => {
  const secretMarker = 'DO_NOT_LOG_TEST_SECRET';
  const networkCause = Object.assign(new Error(secretMarker), {code:'ECONNREFUSED'});
  let simulatedFailure: unknown = Object.assign(new Error(secretMarker), {errorCode:'P1001'});
  const db = {
    $queryRaw: async () => { throw simulatedFailure; },
  } as unknown as PrismaClient;
  const server = createApp(db).listen(0, '127.0.0.1');
  await new Promise<void>((resolve, reject) => {
    server.once('listening', resolve);
    server.once('error', reject);
  });

  const logged: unknown[][] = [];
  const originalConsoleError = console.error;
  console.error = (...args: unknown[]) => { logged.push(args); };
  try {
    const address = server.address();
    assert.ok(address && typeof address !== 'string');
    const base = `http://127.0.0.1:${address.port}`;
    const live = await fetch(`${base}/api/live`);
    assert.equal(live.status, 200);
    assert.deepEqual(await live.json(), { status: 'ok' });

    const ready = await fetch(`${base}/api/health`);
    assert.equal(ready.status, 503);
    const responseText = await ready.text();
    assert.deepEqual(JSON.parse(responseText), { status: 'unavailable', message: 'Database is unavailable.' });
    simulatedFailure = Object.assign(new Error(secretMarker), {cause:networkCause});
    const nestedReady = await fetch(`${base}/api/health`);
    assert.equal(nestedReady.status, 503);
    const nestedResponseText = await nestedReady.text();
    assert.deepEqual(JSON.parse(nestedResponseText), { status: 'unavailable', message: 'Database is unavailable.' });
    assert.deepEqual(logged, [
      ['Database health check failed', {code:'PRISMA_P1001'}],
      ['Database health check failed', {code:'NETWORK_ECONNREFUSED'}],
    ]);
    assert.ok(!JSON.stringify(logged).includes(secretMarker));
    assert.ok(!responseText.includes(secretMarker));
    assert.ok(!nestedResponseText.includes(secretMarker));
  } finally {
    console.error = originalConsoleError;
    await new Promise<void>((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
  }
});
