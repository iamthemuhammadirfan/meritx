'use strict';

globalThis.mountAccountsView = (panel, { request, pakistanDay, dateText, esc }) => {
  const $ = selector => panel.querySelector(selector);
  const dialog = $('#mx-account-dialog');
  const form = $('#mx-account-form');
  const search = $('#mx-account-search');
  const dueOnly = $('#mx-follow-ups-due');
  const list = $('#mx-accounts-list');
  const status = $('#mx-accounts-status');
  const saveStatus = $('#mx-account-save-status');
  const retry = $('#mx-retry-accounts');
  const add = $('#mx-add-account');
  const fields = Array.from(form.querySelectorAll('[name]'));
  const types = { company: 'Private organization', ngo: 'NGO', un: 'UN agency' };
  const registrations = Object.fromEntries(Array.from(form.elements.registration.options, option => [option.value, option.label]));
  const records = new Map();
  let editing;
  let loading;
  let loaded = false;
  let saving = false;

  function keep(account) {
    if ((records.get(account.id)?.revision || 0) <= account.revision) records.set(account.id, account);
  }

  function render() {
    const today = pakistanDay();
    const query = search.value.trim().toLowerCase();
    const isDue = account => account.nextFollowUpOn && account.nextFollowUpOn <= today;
    const accounts = [...records.values()].filter(account =>
      (!dueOnly.checked || isDue(account)) &&
      [account.name, account.city, account.contact, account.owner].join(' ').toLowerCase().includes(query));
    accounts.sort((a, b) => (a.nextFollowUpOn || '9999').localeCompare(b.nextFollowUpOn || '9999') || a.name.localeCompare(b.name));
    const count = [...records.values()].filter(isDue).length;
    $('#mx-accounts-count').textContent = loaded ? `${accounts.length} ${accounts.length === 1 ? 'account' : 'accounts'} · ${count} due` : '';
    list.innerHTML = accounts.map(account => {
      const day = account.nextFollowUpOn;
      const metadata = [types[account.type], account.city, account.owner && `Owner ${account.owner}`].filter(Boolean).join(' · ');
      const portal = account.registrationUrl ? new URL(account.registrationUrl) : null;
      return `<article class="mx-buyer-row">
        <div><h3><button type="button" class="mx-text-button" data-edit-account="${esc(account.id)}">${esc(account.name)}</button></h3>
          <p>${esc(metadata)}</p>${account.contact ? `<p>${esc(account.contact)}</p>` : ''}</div>
        <div><span class="mx-buyer-field-label">Vendor registration</span><span class="mx-registration" data-registration="${esc(account.registration)}">${esc(registrations[account.registration])}</span>
          ${portal?.protocol === 'https:' ? `<a class="mx-vendor-link" href="${esc(portal.href)}" target="_blank" rel="noopener noreferrer">Vendor portal ↗</a>` : ''}</div>
        <div class="mx-next-step" data-due="${Boolean(isDue(account))}">
          <span class="mx-buyer-field-label">Next follow-up</span>
          <strong>${day ? `<time datetime="${esc(day)}">${day < today ? 'Overdue · ' : day === today ? 'Today · ' : ''}${esc(dateText(day))}</time>` : 'No date scheduled'}</strong>
          ${account.followUp ? `<p>${esc(account.followUp)}</p>` : ''}</div>
      </article>`;
    }).join('');
    if (loaded && !accounts.length) {
      list.innerHTML = `<div class="mx-empty"><h3>${records.size ? 'No accounts match these filters.' : 'No buyer accounts yet.'}</h3>
        <p>${records.size ? 'Try another search or clear the due-date filter.' : 'Add an organization to track its vendor registration and next follow-up.'}</p></div>`;
    }
  }

  async function refresh() {
    if (!loaded) status.textContent = 'Loading accounts…';
    retry.hidden = true;
    try {
      const result = await request('/api/accounts', undefined, 'Accounts could not be loaded.');
      result.accounts.forEach(keep);
      loaded = true;
      status.textContent = '';
    } catch {
      status.textContent = 'Accounts could not be refreshed.';
      retry.hidden = false;
    } finally {
      render();
    }
  }

  function load() {
    return loading ??= refresh().finally(() => { loading = undefined; });
  }

  function open(account, initial = {}) {
    editing = account;
    form.reset();
    for (const field of fields) {
      const value = (account || initial)[field.name];
      if (value !== undefined) field.value = value;
    }
    saveStatus.textContent = '';
    $('#mx-account-dialog-title').textContent = account ? 'Edit account' : 'Add account';
    dialog.showModal();
  }

  async function track(buyer) {
    await load();
    const nameKey = name => name.normalize('NFKC').replace(/\s+/g, ' ').trim().toLowerCase();
    const existing = [...records.values()].find(account => nameKey(account.name) === nameKey(buyer.name));
    if (dialog.open || panel.hidden) return;
    open(existing, {
      name: buyer.name, city: buyer.city, type: buyer.type === 'private' ? 'company' : buyer.type,
      contact: buyer.contactLabel, contactDetails: [buyer.email, buyer.phone].filter(Boolean).join(' · '),
      registrationUrl: buyer.registration || '',
      notes: [
        buyer.website && `Organization website ${buyer.website}`,
        buyer.pakistanSource && buyer.pakistanSource !== buyer.contactSource && `Pakistan operation source ${buyer.pakistanSource}`,
        buyer.contactSource && `${buyer.sourceLabel || 'Procurement contact source'} ${buyer.contactSource}`,
      ].filter(Boolean).join('\n'),
    });
  }

  add.addEventListener('click', () => open());
  list.addEventListener('click', event => {
    const edit = event.target.closest('button[data-edit-account]');
    if (edit) open(records.get(edit.dataset.editAccount));
  });
  search.addEventListener('input', render);
  dueOnly.addEventListener('change', render);
  retry.addEventListener('click', load);
  $('#mx-cancel-account').addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => { if (saving) event.preventDefault(); });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (saving) return;
    const input = Object.fromEntries(new FormData(form));
    if (editing) Object.assign(input, { id: editing.id, revision: editing.revision });
    saving = true;
    form.querySelectorAll('fieldset, button').forEach(control => { control.disabled = true; });
    saveStatus.textContent = '';
    try {
      const { account } = await request('/api/accounts', input, 'The account could not be saved.');
      keep(account);
      loaded = true;
      dialog.close();
      render();
      (list.querySelector(`[data-edit-account="${CSS.escape(account.id)}"]`) || add).focus();
      status.textContent = 'Account saved for the team.';
    } catch (error) {
      saveStatus.textContent = error.message;
      if (error.status === 409) load();
    } finally {
      saving = false;
      form.querySelectorAll('fieldset, button').forEach(control => { control.disabled = false; });
    }
  });
  return { load, track };
};
