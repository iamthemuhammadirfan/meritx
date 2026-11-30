'use strict';

const { execFile } = require('node:child_process');
const { access, constants } = require('node:fs/promises');
const path = require('node:path');

function createCollection({ python, script, snapshot }) {
  let status = 'idle';

  async function available() {
    if (path.basename(snapshot) !== 'feed.json') return false;
    try {
      await Promise.all([access(python, constants.X_OK), access(script, constants.R_OK)]);
      return true;
    } catch { return false; }
  }

  async function start() {
    if (!(await available())) return { httpStatus: 503, error: 'Collection is unavailable on this server.' };
    if (status === 'running') return { httpStatus: 409, error: 'Collection is already running.' };
    status = 'running';
    // The scheduled invocation adds --scheduled for its Pakistan-time gate.
    // Both invocations use the collector's lock, database and atomic snapshot.
    execFile(python, [script, '--data-dir', path.dirname(snapshot)],
      { timeout: 20 * 60 * 1000, maxBuffer: 64 * 1024 }, (error, stdout) => {
        if (error) { status = 'failed'; return; }
        try {
          const summary = JSON.parse(stdout);
          if (summary.skipped) status = 'busy';
          else status = summary.sources.some(source => ['unavailable', 'partial'].includes(source.status)) ? 'partial' : 'succeeded';
        } catch { status = 'failed'; }
      });
    return { httpStatus: 202, status };
  }

  async function read() {
    const ready = await available();
    return { status, available: ready };
  }
  return { start, read };
}

module.exports = { createCollection };
