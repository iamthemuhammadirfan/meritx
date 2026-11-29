const fs = require('node:fs');
const path = require('node:path');
const { DatabaseSync } = require('node:sqlite');

function openPrivateDatabase(directory, name, schema) {
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
  const metadata = fs.lstatSync(directory);
  if (!metadata.isDirectory() || (metadata.mode & 0o077)) throw new Error('Private database directory unavailable');
  const filename = path.join(directory, name);
  const descriptor = fs.openSync(filename, fs.constants.O_CREAT | fs.constants.O_RDWR | fs.constants.O_NOFOLLOW, 0o600);
  try {
    const file = fs.fstatSync(descriptor);
    if (!file.isFile() || (file.mode & 0o077)) throw new Error('Private database unavailable');
  } finally { fs.closeSync(descriptor); }
  const db = new DatabaseSync(filename);
  try {
    db.exec('PRAGMA busy_timeout = 2500');
    db.exec(schema);
  } catch (error) { db.close(); throw error; }
  return db;
}

module.exports = { openPrivateDatabase };
