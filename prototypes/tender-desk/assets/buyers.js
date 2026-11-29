'use strict';

globalThis.mountBuyerDirectory = (panel, { request, esc, dateText, trackBuyer }) => {
  const $ = selector => panel.querySelector(selector);
  const list = $('#mx-directory-list');
  const status = $('#mx-directory-status');
  const retry = $('#mx-retry-buyers');
  const search = $('#mx-directory-search');
  const sector = $('#mx-directory-sector');
  const company = $('#mx-directory-company');
  const access = $('#mx-directory-route');
  const kinds = {
    registration: 'Vendor registration',
    portal: 'Supplier portal',
    procurement: 'Procurement contact',
    tenders: 'Tender and supplier information',
    company: 'General company contact',
  };
  let records;
  let loading = false;

  const link = (url, label) => `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
  function render() {
    if (!records) return;
    const query = search.value.trim().toLowerCase();
    const results = [...records.values()].filter(buyer =>
      (!sector.value || buyer.sector === sector.value) &&
      (!company.value || buyer.companyType === company.value) &&
      (!access.value || buyer.route.scope === access.value) &&
      [buyer.name, buyer.sector, buyer.city, buyer.alias].join(' ').toLowerCase().includes(query));
    $('#mx-directory-count').textContent = results.length === records.size
      ? `${records.size} verified companies` : `${results.length} of ${records.size} companies`;
    if (!results.length) {
      list.innerHTML = '<div class="mx-empty"><h3>No companies match these filters.</h3><p>Try another search or clear a filter.</p></div>';
      return;
    }
    list.innerHTML = results.map(buyer => {
      const { route } = buyer;
      const routeLabel = route.scope === 'global' ? 'Global ' + kinds[route.kind].toLowerCase() : kinds[route.kind];
      const location = [buyer.sector, buyer.city || 'Pakistan', buyer.companyType === 'multinational' ? 'Multinational' : 'Pakistan-based'].join(' · ');
      return `<article class="mx-directory-row">
        <div><h3>${esc(buyer.name)}</h3><p>${esc(location)}</p>
          ${link(buyer.pakistanSource, 'Pakistan operation')}</div>
        <div class="mx-directory-route" data-scope="${esc(route.scope)}">
          <strong>${esc(routeLabel)}</strong>
          <div>${link(route.url, route.label)}${route.email ? `<a href="mailto:${esc(route.email)}">${esc(route.email)}</a>` : ''}</div>
          ${route.note ? `<p>${esc(route.note)}</p>` : ''}
        </div>
        <button class="button button--outline button--sm" type="button" data-directory-buyer="${esc(buyer.id)}"
          aria-label="Track buyer ${esc(buyer.name)}">Track buyer</button>
      </article>`;
    }).join('');
  }

  async function load() {
    if (records || loading) return;
    loading = true;
    retry.hidden = true;
    status.textContent = 'Loading buyer directory…';
    try {
      const { buyers, verifiedOn } = await request('/api/buyers', undefined, 'The buyer directory could not be loaded.');
      buyers.sort((a, b) => a.name.localeCompare(b.name));
      records = new Map(buyers.map(buyer => [buyer.id, buyer]));
      for (const name of [...new Set(buyers.map(buyer => buyer.sector))].sort()) sector.add(new Option(name, name));
      const verified = $('#mx-directory-verified');
      verified.dateTime = verifiedOn;
      verified.textContent = `Sources checked ${dateText(verifiedOn)}`;
      status.textContent = '';
      render();
    } catch {
      status.textContent = 'The buyer directory could not be loaded.';
      retry.hidden = false;
    } finally {
      loading = false;
    }
  }

  list.addEventListener('click', event => {
    const button = event.target.closest('button[data-directory-buyer]');
    const buyer = button && records.get(button.dataset.directoryBuyer);
    if (!buyer) return;
    trackBuyer({
      name: buyer.name, city: buyer.city, type: 'private',
      pakistanSource: buyer.pakistanSource, contactSource: buyer.route.url,
      contactLabel: buyer.route.scope === 'company' ? kinds.company : buyer.route.label, email: buyer.route.email,
      sourceLabel: buyer.route.scope === 'company' ? 'Company contact source' : 'Supplier source',
      registration: ['registration', 'portal'].includes(buyer.route.kind) ? buyer.route.url : '',
    });
  });
  search.addEventListener('input', render);
  for (const field of [sector, company, access]) field.addEventListener('change', render);
  retry.addEventListener('click', load);
  return { load };
};
