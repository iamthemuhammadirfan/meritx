const { randomUUID } = require('node:crypto');
const path = require('node:path');
const { AuthError } = require('./auth.cjs');
const { openPrivateDatabase } = require('./private-db.cjs');

const TYPES = ['company', 'ngo', 'un'];
const REGISTRATION = ['not-started', 'in-progress', 'submitted', 'approved', 'declined', 'not-required'];
const FIELDS = {
  name: ['organization name', 160],
  city: ['city', 100],
  contact: ['procurement contact', 160],
  contactDetails: ['work email or phone', 240],
  registrationUrl: ['vendor portal link', 600],
  nextFollowUpOn: ['follow-up date', 10],
  followUp: ['next action', 500],
  notes: ['notes', 1500],
};

function accountInput(input) {
  const { type, registration } = input;
  if (!TYPES.includes(type)) throw new AuthError(400, 'Choose an organization type.');
  if (!REGISTRATION.includes(registration)) throw new AuthError(400, 'Choose a vendor registration status.');
  const account = { type, registration };
  for (const [key, [label, max]] of Object.entries(FIELDS)) {
    const value = input[key] ?? '';
    if (typeof value !== 'string' || value.trim().length > max) {
      throw new AuthError(400, `Enter ${label} using up to ${max} characters.`);
    }
    account[key] = value.trim();
  }
  account.name = account.name.replace(/\s+/g, ' ');
  if (!account.name) throw new AuthError(400, 'Enter an organization name.');
  if (account.registrationUrl) {
    const url = URL.parse(account.registrationUrl);
    if (url?.protocol !== 'https:' || url.username || url.password || url.port) {
      throw new AuthError(400, 'Enter an HTTPS vendor portal link.');
    }
  }
  if (account.nextFollowUpOn) {
    const date = new Date(account.nextFollowUpOn + 'T00:00:00Z');
    if (!/^\d{4}-\d{2}-\d{2}$/.test(account.nextFollowUpOn) || !Number.isFinite(date.getTime())
      || date.toISOString().slice(0, 10) !== account.nextFollowUpOn) {
      throw new AuthError(400, 'Enter a valid follow-up date.');
    }
  }
  return account;
}

function view(row) {
  return {
    ...JSON.parse(row.payload), id: row.id, owner: row.owner, revision: row.revision,
    updatedAt: row.updated_at, updatedBy: row.updated_by,
  };
}

class AccountStore {
  constructor(teamPath, clock) {
    this.directory = path.join(path.dirname(teamPath), 'accounts');
    this.clock = clock;
  }

  database() {
    return this.db ??= openPrivateDatabase(this.directory, 'accounts.sqlite3', `CREATE TABLE IF NOT EXISTS accounts (
      id TEXT PRIMARY KEY, name_key TEXT NOT NULL UNIQUE, owner TEXT NOT NULL,
      updated_at TEXT NOT NULL, updated_by TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, payload TEXT NOT NULL
    )`);
  }

  close() {
    this.db?.close();
    this.db = undefined;
  }

  list() {
    return this.database().prepare('SELECT * FROM accounts ORDER BY updated_at DESC, id').all().map(view);
  }

  save(input, user) {
    const account = accountInput(input);
    const nameKey = account.name.normalize('NFKC').toLowerCase();
    const payload = JSON.stringify(account);
    const now = new Date(this.clock()).toISOString();
    const db = this.database();
    if (input.id === undefined) {
      const row = db.prepare(`INSERT INTO accounts (id, name_key, owner, updated_at, updated_by, payload)
        VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (name_key) DO NOTHING RETURNING *`)
        .get(randomUUID(), nameKey, user.name, now, user.name, payload);
      if (!row) throw new AuthError(409, 'An account with this name already exists.');
      return view(row);
    }
    if (typeof input.id !== 'string' || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(input.id)
      || !Number.isSafeInteger(input.revision) || input.revision < 1) {
      throw new AuthError(400, 'Reopen the account before saving.');
    }
    const row = db.prepare(`UPDATE accounts SET name_key = ?, payload = ?, updated_at = ?, updated_by = ?, revision = revision + 1
      WHERE id = ? AND revision = ? AND NOT EXISTS (SELECT 1 FROM accounts WHERE name_key = ? AND id <> ?) RETURNING *`)
      .get(nameKey, payload, now, user.name, input.id, input.revision, nameKey, input.id);
    if (row) return view(row);
    if (!db.prepare('SELECT 1 FROM accounts WHERE id = ?').get(input.id)) throw new AuthError(404, 'Account unavailable.');
    if (db.prepare('SELECT 1 FROM accounts WHERE name_key = ? AND id <> ?').get(nameKey, input.id)) {
      throw new AuthError(409, 'An account with this name already exists.');
    }
    throw new AuthError(409, 'A teammate saved a newer version. Reopen the account before saving.');
  }
}

module.exports = { AccountStore };
