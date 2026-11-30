const { test, beforeEach, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { TeamStore } = require('./auth.cjs');
const { createServer } = require('./server.cjs');
let dir, team, server, port, now;
const origin = 'https://tenders.meritxsc.com';
beforeEach(async () => {
  dir = await fs.mkdtemp(path.join(os.tmpdir(), 'meritx-team-'));
  now = Date.now(); team = new TeamStore(path.join(dir, 'team.json'), () => now);
  await team.initialize();
  server = createServer({ team, snapshot: path.join(dir, 'feed.json'), evidenceRoot: path.join(dir, 'evidence'), clock: () => now, logError: () => {} });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve)); port = server.address().port;
});
afterEach(async () => { await new Promise(resolve => server.close(resolve)); await fs.rm(dir, { recursive: true, force: true }); });
function request(url, { body, cookie, csrf, requestOrigin = origin, method = body === undefined ? 'GET' : 'POST' } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: url, method,
      headers: { ...(cookie ? { Cookie: cookie } : {}), ...(body === undefined ? {} : { Origin: requestOrigin, 'Content-Type': 'application/json' }), ...(csrf ? { 'X-CSRF-Token': csrf } : {}) } }, response => {
      const chunks = []; response.on('data', chunk => chunks.push(chunk)); response.on('end', () => {
        const text = Buffer.concat(chunks).toString(); resolve({ status: response.statusCode, headers: response.headers, text, json: () => JSON.parse(text) });
      });
    }); req.on('error', reject); req.end(body === undefined ? undefined : JSON.stringify(body));
  });
}
async function account(role = 'admin') {
  const invite = await team.invite(`${role}@example.com`, role, role);
  const result = await request('/api/auth/activate', { body: { token: invite.token, password: 'a-long-test-password' } });
  assert.equal(result.status, 200);
  return { cookie: result.headers['set-cookie'][0].split(';')[0], csrf: result.json().csrf, user: result.json().user, invite };
}
test('anonymous visitors cannot read catalog, readiness, private images or team pages', async () => {
  for (const url of ['/api/tenders', '/api/pursuits', '/api/accounts', '/api/buyers', '/api/collection', '/readyz', '/api/auth/session', '/api/team', `/api/evidence/${'a'.repeat(64)}.png`]) assert.equal((await request(url)).status, 401, url);
  assert.equal((await request('/')).headers.location, '/login');
  assert.equal((await request('/team')).headers.location, '/login');
  assert.equal((await request('/login')).status, 200);
  assert.equal((await request('/healthz')).status, 200);
});
test('members share one private pursuit and stale edits cannot overwrite a newer review', async () => {
  const admin = await account();
  const member = await account('member');
  const snapshot = path.join(dir, 'feed.json');
  const tenderId = 'EPADS-P1';
  const seed = { schemaVersion: 1, generatedAt: new Date(now).toISOString(), sources: [],
    tenders: [{ id: tenderId, title: 'Supply of laptops', closingAt: '2026-11-30T10:00:00+05:00',
      sourceUrl: 'https://epads.gov.pk/notice', documents: [{ label: 'Tender pack', url: 'https://epads.gov.pk/pack' }], internalNote: 'private collector note' }] };
  await fs.writeFile(snapshot, JSON.stringify(seed));
  const pursue = { body: { tenderId } };
  assert.equal((await request('/api/pursuits', pursue)).status, 401);
  assert.equal((await request('/api/pursuits', { ...pursue, cookie: member.cookie })).status, 403);
  assert.equal((await request('/api/pursuits', { ...member, body: { tenderId: 'missing' } })).status, 404);
  const results = await Promise.all([request('/api/pursuits', { ...member, ...pursue }), request('/api/pursuits', { ...admin, ...pursue })]);
  assert.deepEqual(results.map(result => result.status).sort(), [200, 201]);
  const first = results[0].json().pursuit;
  assert.deepEqual(results[1].json().pursuit, first);
  assert.equal(first.decision, 'in-review');
  assert.equal(first.tender.internalNote, undefined);
  const requirements = [{ requirement: 'Three similar contracts', source: 'Bidding document, p. 30', status: 'unverified', evidence: '', followUp: 'Collect signed completion letters' }];
  const body = { tenderId, revision: first.revision, decision: 'hold', reason: 'Contracts await verification.', requirements };
  const save = (user, input) => request('/api/pursuits/review', { ...user, body: input });
  assert.equal((await save(member, { ...body, reason: ' ' })).status, 400);
  assert.equal((await save(member, { ...body, requirements: [{ ...requirements[0], source: '' }] })).status, 400);
  const saved = await save(member, body);
  assert.equal(saved.status, 200);
  assert.equal(saved.json().pursuit.updatedBy, 'member');
  assert.equal((await save(admin, body)).status, 409);
  await fs.unlink(snapshot);
  await new Promise(resolve => server.close(resolve));
  server = createServer({ team, snapshot, clock: () => now });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  port = server.address().port;
  const reopened = await request('/api/pursuits', admin);
  assert.equal(reopened.headers['cache-control'], 'no-store');
  assert.deepEqual(reopened.json().pursuits, [saved.json().pursuit]);
  assert.equal((await request('/api/pursuits', { ...admin, ...pursue })).status, 200);
  assert.equal((await request('/pursuits/reviews.sqlite3', admin)).status, 404);
});
test('buyer accounts are shared privately and edits are revision checked', async () => {
  const admin = await account();
  const member = await account('member');
  const details = { name: 'Test Buyer', type: 'company', city: 'Lahore', registration: 'submitted',
    registrationUrl: 'https://example.com/vendors', contact: 'Procurement',
    contactDetails: 'procurement@example.com', nextFollowUpOn: '2026-12-03',
    followUp: 'Confirm the registration is complete.', notes: 'New branch.' };
  const save = (user, body) => request('/api/accounts', { ...user, body });
  assert.equal((await save({ cookie: admin.cookie }, details)).status, 403);
  assert.equal((await save(admin, { ...details, nextFollowUpOn: '2026-02-30' })).status, 400);
  assert.equal((await save(admin, { ...details, registrationUrl: 'javascript:alert(1)' })).status, 400);
  const creation = await save(member, details);
  assert.equal(creation.status, 201);
  const created = creation.json().account;
  assert.equal(created.owner, 'member');
  assert.equal((await save(admin, { ...details, name: '  test   buyer ' })).status, 409);
  const firstList = await request('/api/accounts', admin);
  assert.deepEqual(firstList.json().accounts, [created]);
  assert.equal(firstList.headers['cache-control'], 'no-store');
  const updated = await save(admin, { ...created, registration: 'approved', nextFollowUpOn: '' });
  assert.equal(updated.status, 200);
  const saved = updated.json().account;
  assert.equal(saved.owner, 'member');
  assert.equal(saved.updatedBy, 'admin');
  assert.equal(saved.revision, 2);
  assert.equal(saved.nextFollowUpOn, '');
  assert.equal((await save(member, created)).status, 409);
  await new Promise(resolve => server.close(resolve));
  server = createServer({ team, snapshot: path.join(dir, 'feed.json'), clock: () => now });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  port = server.address().port;
  assert.deepEqual((await request('/api/accounts', member)).json().accounts, [saved]);
  assert.equal((await request('/accounts/accounts.sqlite3', member)).status, 404);
});
test('the private buyer directory exposes sourced company profiles through a read-only endpoint', async () => {
  const member = await account('member');
  const response = await request('/api/buyers', member);
  assert.equal(response.status, 200);
  assert.equal(response.headers['cache-control'], 'no-store');
  const { buyers, verifiedOn } = response.json();
  assert.match(verifiedOn, /^\d{4}-\d{2}-\d{2}$/);
  assert.ok(buyers.length >= 50);
  assert.equal(new Set(buyers.map(buyer => buyer.id)).size, buyers.length);
  assert.equal(new Set(buyers.map(buyer => buyer.name.toLowerCase())).size, buyers.length);
  assert.ok(buyers.filter(buyer => buyer.sector === 'Biodiesel').length >= 2);
  assert.ok(buyers.some(buyer => buyer.companyType === 'multinational'));
  for (const buyer of buyers) {
    assert.ok(buyer.id && buyer.name && buyer.sector && buyer.route.label);
    assert.ok(['multinational', 'pakistan'].includes(buyer.companyType));
    assert.ok(['pakistan', 'global', 'company'].includes(buyer.route.scope));
    assert.ok(['registration', 'portal', 'procurement', 'tenders', 'company'].includes(buyer.route.kind));
    assert.equal(buyer.route.scope === 'company', buyer.route.kind === 'company');
    for (const source of [buyer.pakistanSource, buyer.route.url]) {
      const url = new URL(source);
      assert.equal(url.protocol, 'https:');
      assert.equal(url.username + url.password, '');
    }
    if (buyer.route.email) assert.match(buyer.route.email, /^[\w.+-]+@[\w.-]+\.[a-z]{2,}$/i);
  }
  const head = await request('/api/buyers', { ...member, method: 'HEAD' });
  assert.equal(head.status, 200);
  assert.equal(head.text, '');
  assert.equal((await request('/api/buyers', { ...member, body: {} })).status, 405);
  assert.equal((await request('/data/buyers.json', member)).status, 404);
});
test('only an administrator can start a collection and simultaneous requests start one worker', async () => {
  const admin = await account();
  const member = await account('member');
  const snapshot = path.join(dir, 'feed.json');
  const collectorScript = path.join(dir, 'worker.cjs');
  await fs.writeFile(collectorScript, `
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    assert.equal(process.argv.length, 4);
    assert.equal(process.argv[2], '--data-dir');
    assert.equal(fs.realpathSync(process.argv[3]), fs.realpathSync(__dirname));
    fs.appendFileSync(__dirname + '/runs', 'run\\n');
    const wait = setInterval(() => {
      if (!fs.existsSync(__dirname + '/finish')) return;
      clearInterval(wait);
      const feed = { schemaVersion: 1, generatedAt: new Date().toISOString(), sources: [], tenders: [] };
      fs.writeFileSync(__dirname + '/pending.json', JSON.stringify(feed));
      fs.renameSync(__dirname + '/pending.json', __dirname + '/feed.json');
      console.log(JSON.stringify({ sources: [{ status: 'connected' }] }));
    }, 10);
    setTimeout(() => process.exit(1), 5000).unref();
  `);
  await new Promise(resolve => server.close(resolve));
  server = createServer({ team, snapshot, collectorPython: process.execPath, collectorScript });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  port = server.address().port;
  const collect = (user, body = {}) => request('/api/collection', { ...user, body });
  assert.equal((await collect({})).status, 401);
  assert.equal((await collect(member)).status, 403);
  assert.equal((await request('/api/collection', member)).status, 403);
  assert.equal((await collect({ cookie: admin.cookie })).status, 403);
  assert.equal((await collect(admin, { source: 'https://example.test/' })).status, 400);
  assert.deepEqual((await request('/api/collection', admin)).json(), { status: 'idle', available: true });
  const results = await Promise.all([collect(admin), collect(admin)]);
  assert.deepEqual(results.map(response => response.status).sort(), [202, 409]);
  assert.equal((await request('/api/collection', admin)).json().status, 'running');
  await fs.writeFile(path.join(dir, 'finish'), '');
  let status = 'running';
  for (let attempt = 0; status === 'running' && attempt < 100; attempt++) {
    await new Promise(resolve => setTimeout(resolve, 20));
    status = (await request('/api/collection', admin)).json().status;
  }
  assert.equal(status, 'succeeded');
  assert.equal(await fs.readFile(path.join(dir, 'runs'), 'utf8'), 'run\n');
  assert.equal((await request('/api/tenders', admin)).status, 200);
});
test('activation is single-use and issues a secure cookie without storing plaintext credentials', async () => {
  const user = await account();
  const replay = await request('/api/auth/activate', { body: { token: user.invite.token, password: 'a-long-test-password' } });
  assert.equal(replay.status, 400);
  const session = await request('/api/auth/session', user);
  assert.equal(session.json().user.role, 'admin');
  const stored = await fs.readFile(team.filename, 'utf8');
  assert.equal(stored.includes('a-long-test-password'), false);
  assert.equal(stored.includes(user.cookie.split('=')[1]), false);
  assert.equal(stored.includes(user.invite.token), false);
  assert.equal((await fs.stat(team.filename)).mode & 0o077, 0);
  const login = await request('/api/auth/login', { body: { email: 'admin@example.com', password: 'a-long-test-password' } });
  assert.match(login.headers['set-cookie'][0], /HttpOnly; SameSite=Strict; Max-Age=28800; Secure/);
  assert.match(login.headers['set-cookie'][0], /^__Host-/);
});
test('invitation expiry and password minimum are enforced', async () => {
  const invite = await team.invite('person@example.com', 'Person');
  assert.equal((await request('/api/auth/activate', { body: { token: invite.token, password: 'short' } })).status, 400);
  now += 49 * 3600_000;
  assert.equal((await request('/api/auth/activate', { body: { token: invite.token, password: 'a-long-test-password' } })).status, 400);
});
test('session survives process restart, expires and is revoked by logout', async () => {
  const user = await account();
  assert.ok(await new TeamStore(team.filename, () => now).authenticate(user.cookie.split('=')[1]));
  assert.equal((await request('/api/auth/logout', { ...user, body: {} })).status, 200);
  assert.equal((await request('/api/auth/session', user)).status, 401);
  const fresh = await account(); now += 9 * 3600_000;
  assert.equal((await request('/api/auth/session', fresh)).status, 401);
});
test('cross-site and CSRF-free mutations fail and members cannot manage accounts', async () => {
  const admin = await account();
  assert.equal((await request('/api/auth/logout', { cookie: admin.cookie, body: {} })).status, 403);
  assert.equal((await request('/api/auth/logout', { ...admin, requestOrigin: 'https://attacker.invalid', body: {} })).status, 403);
  assert.equal((await request('/api/auth/login', { body: { email: 'admin@example.com', password: 'a-long-test-password' }, requestOrigin: 'https://attacker.invalid' })).status, 403);
  const member = await account('member');
  assert.equal((await request('/api/team', member)).status, 403);
  assert.equal((await request('/api/team/invite', { ...member, body: { email: 'new@example.com', name: 'New', role: 'admin' } })).status, 403);
  assert.equal((await request('/api/team/disable', { ...admin, body: { id: admin.user.id } })).status, 400);
  assert.equal((await request('/api/team/invite', { ...admin, body: { email: 'admin@example.com', name: 'Self', role: 'admin' } })).status, 400);
  assert.equal((await request('/api/auth/session', admin)).status, 200);
  assert.equal((await request('/api/team/disable', { ...admin, body: { id: member.user.id } })).status, 200);
  assert.equal((await request('/api/auth/session', member)).status, 401);
});
test('password reset revokes sessions and repeated failures are throttled across restarts', async () => {
  const member = await account('member');
  await team.invite('member@example.com', 'Member');
  assert.equal((await request('/api/auth/session', member)).status, 401);
  for (let i = 0; i < 8; i++) assert.equal((await request('/api/auth/login', { body: { email: 'member@example.com', password: 'wrong' } })).status, 401);
  await assert.rejects(new TeamStore(team.filename, () => now).login('member@example.com', 'wrong', 'other'), error => error.status === 429);
  now += 16 * 60_000;
  assert.equal((await request('/api/auth/login', { body: { email: 'member@example.com', password: 'wrong' } })).status, 401);
});
test('evidence requires authentication, uses private caching and cannot follow escaping symlinks', async () => {
  const admin = await account(); const id = 'a'.repeat(64);
  await fs.mkdir(path.join(dir, 'evidence'));
  await fs.writeFile(path.join(dir, 'evidence', id + '.png'), 'image');
  const result = await request('/api/evidence/' + id + '.png', admin);
  assert.equal(result.status, 200); assert.equal(result.headers['cache-control'], 'private, no-store');
  await fs.symlink(team.filename, path.join(dir, 'evidence', 'b'.repeat(64) + '.png'));
  assert.equal((await request('/api/evidence/' + 'b'.repeat(64) + '.png', admin)).status, 404);
  assert.equal((await request('/api/evidence/%2e%2e/team.json', admin)).status, 404);
});
test('missing or broadly readable credential store fails closed', async () => {
  const admin = await account(); await fs.chmod(team.filename, 0o644);
  assert.equal((await request('/api/auth/session', admin)).status, 503);
  await fs.unlink(team.filename);
  assert.equal((await request('/api/auth/session', admin)).status, 503);
});
