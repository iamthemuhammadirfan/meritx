#!/usr/bin/env python3
"""Collect public official notices; publish an atomic, provenance-bearing feed.

Run under Python 3.11+ outside the web root. No model, private company details,
browser session, paid data source or API key is needed for these connectors.
"""

import argparse
import ast
from datetime import datetime, timedelta
import fcntl
import hashlib
from io import BytesIO
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from pypdf import PdfReader

PKT = ZoneInfo('Asia/Karachi')
OFFICIAL_RUN_HOUR = 6
AGENT = 'MeritXTenderDesk/1.0 (+https://tenders.meritxsc.com/)'
ALLOWED_HOSTS = {'epads.gov.pk', 'www.epads.gov.pk', 'pa.epads.gov.pk',
                 'pitb.gov.pk', 'www.pitb.gov.pk', 'eproc.punjab.gov.pk', 'ep.punjab.gov.pk',
                 'epms.ppra.gov.pk', 'islamic-relief.org.pk', 'shifafoundation.org', 'pakistan.iom.int',
                 'ke.com.pk', 'lums.edu.pk', 'sahsol.lums.edu.pk', 'tenders.uol.edu.pk',
                 'apprenticeship.brightspyre.com'}
MINIMUM_DELAYS = {'islamic-relief.org.pk': 10}
PRESS_LIST = 'https://epms.ppra.gov.pk/public/tenders/active-tenders'
PRESS_DETAIL = '/public/tenders/tender-details/'
ISLAMIC_RELIEF = 'https://islamic-relief.org.pk/tenders/'
SHIFA = 'https://shifafoundation.org/tender-notice/'
IOM = 'https://pakistan.iom.int/procurement-opportunities'
KE = 'https://ke.com.pk/suppliers/'
LUMS = 'https://lums.edu.pk/procurement-tenders'
UOL = 'https://tenders.uol.edu.pk/'
BRIGHTSPYRE = 'https://apprenticeship.brightspyre.com/jobs?category=604'
DATE_PATTERN = r'(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+[A-Za-z]+\s+\d{1,2},\s+\d{4}\s+\d{1,2}:\d{2}\s*[AP]M'
RULES = {
    'IT equipment': r'\b(?:laptops?|desktops?|computers?|workstations?|servers?|printers?|toner cartridges?|scanners?|tablets?|it hardware|it equipment|san storage|data cent(?:er|re))\b',
    'Networking': r'\b(?:network(?:ing|s)?|switch(?:es)?|routers?|firewalls?|wi[ -]?fi|cabling|fiber|fibre|internet connectivity)\b',
    'CCTV': r'\b(?:cctv|surveillance|security cameras?|nvr|dvr|access control)\b',
    'Software': r'\b(?:software|websites?|web portals?|erp|crm|customer relationship management|web applications?|mobile applications?|application development|reporting portal|dashboard)\b',
    'IT support': r'\b(?:it support|technical support|ict support|it maintenance|computer maintenance|it services|computer repair)\b',
}
CITIES = ('Lahore', 'Islamabad', 'Rawalpindi', 'Karachi', 'Multan', 'Faisalabad',
          'Peshawar', 'Quetta', 'Gujranwala', 'Sialkot', 'Bahawalpur', 'Haripur',
          'Hyderabad', 'Sukkur', 'Muzaffarabad', 'Gilgit')
SOURCES = [
    {'key': 'federal-epads', 'name': 'Federal EPADS', 'region': 'Federal',
     'url': 'https://epads.gov.pk/', 'coverage': 'Public open procurements, all published listing pages.'},
    {'key': 'punjab-pitb', 'name': 'Punjab Information Technology Board', 'region': 'Punjab',
     'url': 'https://pitb.gov.pk/tendernotices', 'coverage': 'Official PITB notices; recent listings. Other Punjab departments are not yet included.'},
    {'key': 'punjab-central', 'name': 'Punjab central procurement portal', 'region': 'Punjab',
     'url': 'https://eproc.punjab.gov.pk/ActiveTenders.aspx',
     'coverage': 'The central portal is being checked for availability. Its notices are not included yet.'},
    {'key': 'federal-print', 'name': 'Federal PPRA advertisements', 'region': 'Federal',
     'url': PRESS_LIST, 'coverage': 'Official advertisement copies attached to selected current PPRA notices. Publisher and edition coverage is not established.'},
    {'key': 'ngo-islamic-relief', 'name': 'Islamic Relief Pakistan', 'region': 'Pakistan', 'buyerType': 'ngo',
     'url': ISLAMIC_RELIEF, 'coverage': 'Issuer tender table and document links. Check the tender pack for deadlines.',
     'buyerDetails': {'websiteUrl': 'https://islamic-relief.org.pk/', 'registrationUrl': ISLAMIC_RELIEF}},
    {'key': 'ngo-shifa', 'name': 'Shifa Foundation', 'region': 'Pakistan', 'buyerType': 'ngo',
     'url': SHIFA, 'coverage': 'Issuer-published tenders and supplier prequalification notices.',
     'buyerDetails': {'websiteUrl': 'https://shifafoundation.org/'}},
    {'key': 'un-iom', 'name': 'IOM Pakistan', 'region': 'Pakistan', 'buyerType': 'un',
     'url': IOM, 'coverage': 'Open notices in the IOM Pakistan country-office listing.',
     'buyerDetails': {'websiteUrl': 'https://pakistan.iom.int/'}},
    {'key': 'private-ke', 'name': 'K-Electric', 'region': 'Pakistan', 'buyerType': 'private',
     'url': KE, 'coverage': 'Public supplier notices and published tender documents. Participation is through SAP Ariba.',
     'buyerDetails': {'websiteUrl': 'https://ke.com.pk/', 'city': 'Karachi', 'registrationUrl': KE,
                      'contactLabel': 'Supplier registration and SAP Ariba helpdesk', 'contactSourceUrl': KE}},
    {'key': 'private-lums', 'name': 'Lahore University of Management Sciences', 'region': 'Punjab', 'buyerType': 'private',
     'url': LUMS, 'coverage': 'Up to 16 linked tender documents, prioritizing recent upload folders.',
     'buyerDetails': {'websiteUrl': 'https://lums.edu.pk/', 'city': 'Lahore', 'contactLabel': 'Procurement Office',
                      'contactSourceUrl': 'https://lums.edu.pk/offices-directory/p'}},
    {'key': 'private-uol', 'name': 'The University of Lahore', 'region': 'Punjab', 'buyerType': 'private',
     'url': UOL, 'coverage': 'The university’s IT vendor registration invitation and published procurement contacts.',
     'buyerDetails': {'websiteUrl': 'https://uol.edu.pk/', 'city': 'Lahore', 'registrationUrl': UOL,
                      'contactLabel': 'IT Services procurement', 'contactSourceUrl': UOL}},
    {'key': 'brightspyre-tenders', 'name': 'BrightSpyre tenders', 'region': 'Pakistan',
     'url': BRIGHTSPYRE, 'coverage': 'Procurement posts on the first page of BrightSpyre’s public Tender category.'},
]


def clean(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def iso_now():
    return datetime.now(PKT).isoformat(timespec='seconds')


def scheduled_hour(hours, now=None):
    # Native cron wakes hourly in the host timezone. Collection follows PKT,
    # including when the host transitions between standard and daylight time.
    return (now or datetime.now(PKT)).astimezone(PKT).hour in hours


def configure_logging(log_file=None):
    options = {}
    if log_file is not None:
        os.umask(0o077)
        log_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        options['handlers'] = [RotatingFileHandler(log_file, maxBytes=512_000, backupCount=2, encoding='utf-8')]
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', **options)


def parse_date(value):
    value = clean(value)
    for pattern in ('%A, %B %d, %Y %I:%M %p', '%b %d, %Y', '%B %d, %Y', '%d %b %Y', '%d %B %Y', '%Y-%m-%d'):
        try:
            parsed = datetime.strptime(value, pattern)
            return parsed.replace(tzinfo=PKT).isoformat() if '%I' in pattern else parsed.date().isoformat()
        except ValueError:
            continue
    return None  # Never manufacture an absolute deadline from "3h Left".


def classify(title):
    matches = []
    for category, expression in RULES.items():
        match = re.search(expression, title, re.I)
        if match:
            if category == 'Networking' and match.group(0).lower() in ('network', 'networks') and re.search(r'\b(?:gso|grid|transmission|stone masonry|\d+\s*kv)\b', title, re.I):
                continue  # Electricity infrastructure is not an IT network.
            if category == 'Networking' and match.group(0).lower().startswith('switch') and re.search(
                    r'\b(?:vcb|sf6|pole[- ]?mount|earthing|switchgear|\d+\s*kv)\b', title, re.I):
                continue  # An electrical switch is not a network switch.
            if category == 'IT equipment' and re.search(r'computer[ -]based interlocking|\bCBI\b.*signall?ing', title, re.I) and not re.search(r'\b(?:laptop|desktop|server|printer|workstation)\b', title, re.I):
                continue  # Railway signalling is outside ordinary IT supply.
            matches.append({'category': category, 'keyword': match.group(0)})
    return matches


def infer_location(title, buyer):
    if re.search(r'across Pakistan|throughout Pakistan|nationwide', title, re.I):
        return {'city': 'Multiple locations', 'basis': 'title'}
    for text, basis in ((title, 'title'), (buyer, 'buyer')):
        found = [city for city in CITIES if re.search(r'\b' + city + r'\b', text, re.I)]
        if len(found) == 1:
            return {'city': found[0], 'basis': basis}
        if len(found) > 1:
            return {'city': 'Multiple locations', 'basis': basis}
    return {'city': 'Location not stated', 'basis': 'unknown'}


def classify_newspaper(text):
    """Do not mistake a notice's submission website for website-development work."""
    matches = {}
    for line in text.splitlines():
        for match in classify(line):
            if match['category'] == 'Software' and re.search(r'\bsoftware\s+(?:technology\s+park|export\s+board)\b', line, re.I):
                continue  # A buyer's postal address does not establish scope.
            if match['category'] == 'Software' and re.search(r'web|portal|dashboard', match['keyword'], re.I):
                if not re.search(r'\b(?:develop\w*|design\w*|maintain\w*|maintenance|upgrade\w*|hosting|implementation)\b', line, re.I):
                    continue
            matches.setdefault(match['category'], match)
    urdu = {'IT equipment': r'کمپیوٹر|پرنٹر|لیپ ٹاپ', 'Networking': r'نیٹ ورک',
            'CCTV': r'سی سی ٹی وی', 'Software': r'سافٹ ویئر', 'IT support': r'آئی ٹی سپورٹ'}
    for category, expression in urdu.items():
        match = re.search(expression, text)
        if match:
            matches.setdefault(category, {'category': category, 'keyword': match[0]})
    return list(matches.values())


def safe_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.hostname not in ALLOWED_HOSTS or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError('Source URL is outside the approved public hosts')
    return url


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Client:
    def __init__(self, cache):
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.opener = build_opener(SafeRedirect())
        self.robots = {}
        self.last_request = {}

    def raw(self, url, timeout=20, pdf=False):
        safe_url(url)
        host = urlsplit(url).hostname
        policy = self.robots.get(host)
        delay = max(0.65, MINIMUM_DELAYS.get(host, 0), (policy.crawl_delay(AGENT) or 0) if policy else 0)
        time.sleep(max(0, delay - (time.monotonic() - self.last_request.get(host, 0))))
        self.last_request[host] = time.monotonic()
        request = Request(url, headers={'User-Agent': AGENT, 'Accept': 'application/pdf' if pdf else 'text/html,text/plain;q=0.9'})
        with self.opener.open(request, timeout=timeout) as response:
            safe_url(response.url)
            body = response.read(6_000_001)
            if len(body) > 6_000_000:
                raise ValueError('Source response exceeds the configured limit')
            return body if pdf else body.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')

    def get_pdf(self, url):
        self.check_robots(url)
        body = self.raw(url, timeout=8, pdf=True)
        if b'%PDF-' not in body[:1024]:
            raise ValueError('Issuer did not return a PDF document')
        return body

    def check_robots(self, url):
        host = urlsplit(url).hostname
        if host not in self.robots:
            parser = RobotFileParser()
            robot_url = 'https://' + host + '/robots.txt'
            try:
                parser.parse(self.raw(robot_url).splitlines())
            except HTTPError as error:
                if error.code in (404, 410):
                    parser.parse([])
                else:
                    raise ValueError('Source crawler policy could not be verified (HTTP %s)' % error.code)
            self.robots[host] = parser
        if not self.robots[host].can_fetch(AGENT, url):
            raise ValueError('Source crawler policy excludes this URL')

    def get(self, url):
        self.check_robots(url)
        last_error = None
        for attempt in range(2):
            try:
                html = self.raw(url)
                if not html.strip():
                    raise ValueError('Source returned an empty response')
                digest = datetime.now(PKT).date().isoformat() + '-' + hashlib.sha256(url.encode()).hexdigest()
                atomic_write(self.cache / (digest + '.html'), html)
                return html
            except (URLError, TimeoutError, OSError) as error:
                last_error = error
                if isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504):
                    break
                time.sleep(1 + attempt)
        raise last_error


def parse_federal(html):
    soup = BeautifulSoup(html, 'html.parser')
    records = []
    for row in soup.select('table tbody tr'):
        cells = row.find_all('td', recursive=False)
        link = row.select_one('a[href^="/opportunities/federal/procurements/"]')
        if not link or len(cells) < 4:
            continue
        title_node = link.find(attrs={'title': True})
        title = clean(title_node.get('title') if title_node else link.get_text(' ', strip=True))
        buyer_nodes = [node for node in cells[1].select('span[title]') if not link.find(lambda child: child is node)]
        buyer = clean(buyer_nodes[-1].get('title')) if buyer_nodes else 'Buyer not stated'
        reference = re.search(r'\bP\d+\b', cells[1].get_text(' ', strip=True))
        if not reference:
            raise ValueError('Federal listing reference format changed')
        timing = cells[2].get_text(' ', strip=True)
        dates = re.search(r'Published On:\s*(.*?)\s*Closing On:\s*(.*)', timing, re.S)
        if not dates:
            raise ValueError('Federal listing dates are missing')
        published, closing = parse_date(dates.group(1)), parse_date(dates.group(2))
        if not published:
            raise ValueError('Federal publication date could not be parsed')
        records.append({'id': 'EPADS-' + reference.group(), 'reference': reference.group(),
                        'sourceKey': 'federal-epads', 'title': title, 'buyer': buyer,
                        'region': 'Federal', 'sourceUrl': urljoin('https://epads.gov.pk/', link['href']),
                        'publishedAt': published, 'closingAt': closing,
                        'datePrecision': 'time' if closing else 'unknown',
                        'procurementType': clean(cells[3].get_text(' ', strip=True)),
                        'amendmentFlag': 'Under Corrigendum' in cells[1].get_text(' ', strip=True),
                        'documents': [], 'location': infer_location(title, buyer)})
    if not records:
        raise ValueError('Federal listing structure changed or no records were returned')
    pages = [int(parse_qs(urlsplit(a['href']).query)['page'][0]) for a in soup.select('.pagination a[href]') if 'page' in parse_qs(urlsplit(a['href']).query)]
    return records, max(pages, default=1)


def parse_pitb(html):
    soup = BeautifulSoup(html, 'html.parser')
    records = []
    for row in soup.select('table tbody tr'):
        title_node = row.select_one('td.views-field-title')
        file_link = row.select_one('td.views-field-field-tenderfile a[href]')
        dates = row.select('time')
        if not title_node or not file_link or len(dates) != 2:
            continue
        title = clean(title_node.get_text(' ', strip=True))
        published, closing = [parse_date(node.get_text(' ', strip=True)) for node in dates]
        if not published or not closing:
            raise ValueError('PITB dates could not be parsed')
        document = safe_url(urljoin('https://pitb.gov.pk/', file_link['href']))
        identifier = hashlib.sha256(document.encode()).hexdigest()[:16]
        location = infer_location(title, '')
        if location['basis'] == 'unknown':
            location = {'city': 'Lahore', 'basis': 'buyer'}  # PITB's published office location; delivery location is unverified.
        records.append({'id': 'PITB-' + identifier, 'reference': None, 'sourceKey': 'punjab-pitb',
                        'title': title, 'buyer': 'Punjab Information Technology Board', 'region': 'Punjab',
                        'sourceUrl': 'https://pitb.gov.pk/tendernotices', 'publishedAt': published,
                        'closingAt': closing, 'datePrecision': 'date', 'procurementType': 'Official departmental notice',
                        'amendmentFlag': bool(re.search(r'corrigendum|amendment', title, re.I)),
                        'documents': [{'label': 'Official bidding document / notice', 'url': document}], 'location': location})
    if not records:
        raise ValueError('PITB listing structure changed or no records were returned')
    next_page = soup.select_one('li.pager__item--next a[href]')
    return records, urljoin('https://pitb.gov.pk/tendernotices', next_page['href']) if next_page else None


def parse_federal_detail(html):
    soup = BeautifulSoup(html, 'html.parser')
    iframe = soup.select_one('iframe.iframe-content[src]')
    return safe_url(iframe['src']) if iframe else None


def parse_timer_deadline(html):
    # EPADS' own showBiddingTimer implementation multiplies this Unix value by
    # 1000 and compares it with Date.now(). Read the value; never execute source JS.
    timer = re.search(r'showBiddingTimer\(\s*[\"\'](\d{10})[\"\']\s*,', html)
    if not timer:
        return None
    parsed = datetime.fromtimestamp(int(timer.group(1)), PKT)
    return parsed.isoformat() if 2000 <= parsed.year <= 2100 else None


def parse_sbd(html):
    soup = BeautifulSoup(html, 'html.parser')
    notice = soup.select_one('#nit-doc')
    if not notice:
        return {}
    text = clean(notice.get_text(' ', strip=True))
    match = re.search(r'on or before\s+(' + DATE_PATTERN + ')', text, re.I)
    bds = soup.select_one('#bds-doc')
    if not match and bds:
        match = re.search(r'deadline for bids submission is\s*:\s*(' + DATE_PATTERN + ')', clean(bds.get_text(' ', strip=True)), re.I)
    result = {'documentDeadline': parse_date(match.group(1)) if match else None}
    # Contact paragraphs provide a buyer address, not a delivery-site guarantee.
    paragraphs = [clean(node.get_text(' ', strip=True)) for node in notice.select('p')]
    address = ' '.join(paragraphs[-2:])
    found = [city for city in CITIES if re.search(r'\b' + city + r'\b', address, re.I)]
    if len(found) == 1:
        result['buyerCity'] = found[0]
    return result


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(0o600)
    temporary.replace(path)


def connect_db(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript('''
      PRAGMA journal_mode=WAL;
      CREATE TABLE IF NOT EXISTS notices(id TEXT PRIMARY KEY, source_key TEXT NOT NULL,
        payload TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, listed INTEGER NOT NULL DEFAULT 1);
      CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY, notice_id TEXT NOT NULL,
        recorded_at TEXT NOT NULL, fields TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS source_state(source_key TEXT PRIMARY KEY, payload TEXT NOT NULL);
    ''')
    return connection


def update_records(db, records, now, complete=False, source_key=None):
    if complete:
        db.execute('UPDATE notices SET listed=0 WHERE source_key=?', (source_key,))
    for record in records:
        previous = db.execute('SELECT * FROM notices WHERE id=?', (record['id'],)).fetchone()
        first_seen = previous['first_seen'] if previous else now
        if previous:
            old = json.loads(previous['payload'])
            tracked = ('title', 'closingAt', 'datePrecision', 'amendmentFlag')
            fields = {key: {'before': old.get(key), 'after': record.get(key)} for key in tracked
                      if old.get(key) != record.get(key)
                      and not (key in ('closingAt', 'datePrecision') and old.get('datePrecision') == 'unknown')}
            if fields:
                db.execute('INSERT INTO changes(notice_id,recorded_at,fields) VALUES(?,?,?)', (record['id'], now, json.dumps(fields)))
        record['firstSeenAt'] = first_seen
        record['lastSeenAt'] = now
        record['matches'] = classify_newspaper(record['title'] + '\n' + record.get('ocrText', '')) if record.get('newspaper') else classify(record['title'])
        record['eligibility'] = 'Not assessed — company details not added'
        record['documents'] = record.get('documents', [])
        db.execute('INSERT INTO notices(id,source_key,payload,first_seen,last_seen,listed) VALUES(?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,last_seen=excluded.last_seen,listed=1',
                   (record['id'], record['sourceKey'], json.dumps(record, ensure_ascii=False), first_seen, now))


def collect_federal(client, db, now, detail_limit=120):
    records, pages = parse_federal(client.get(SOURCES[0]['url']))
    if pages > 40:
        raise ValueError('Federal pagination exceeded its safety limit')
    for page in range(2, pages + 1):
        logging.info('Federal listing page %s/%s', page, pages)
        items, _ = parse_federal(client.get('https://epads.gov.pk/?' + urlencode({'page': page})))
        records.extend(items)
    identifiers = [item['id'] for item in records]
    if len(set(identifiers)) < len(identifiers) * 0.9:
        raise ValueError('Federal pagination repeated too many records')
    records = list({item['id']: item for item in records}.values())
    relevant = sorted([r for r in records if classify(r['title'])], key=lambda r: (r['location']['city'] != 'Lahore', r['closingAt'] is not None))
    detail_errors = 0
    for index, record in enumerate(relevant[:detail_limit]):
        if index % 10 == 0:
            logging.info('Federal bidding document %s/%s', index + 1, min(detail_limit, len(relevant)))
        old = db.execute('SELECT payload FROM notices WHERE id=?', (record['id'],)).fetchone()
        old = json.loads(old['payload']) if old else {}
        try:
            document_url = old.get('detailUrl')
            if not document_url or not record['closingAt']:
                detail_html = client.get(record['sourceUrl'])
                document_url = parse_federal_detail(detail_html)
                if not record['closingAt']:
                    record['closingAt'] = parse_timer_deadline(detail_html)
                    if record['closingAt']:
                        record['datePrecision'] = 'time'
                        record['deadlineBasis'] = 'official page countdown timestamp'
                record['detailVerifiedAt'] = now
            if not document_url:
                continue
            document = parse_sbd(client.get(document_url))
            record['detailUrl'] = document_url
            record['detailVerifiedAt'] = now
            record['documents'] = [{'label': 'Official bidding document', 'url': document_url}]
            if not record['closingAt'] and document.get('documentDeadline'):
                record['closingAt'] = document['documentDeadline']
                record['datePrecision'] = 'time'
            elif record['closingAt'] and document.get('documentDeadline') and record['closingAt'] != document['documentDeadline']:
                record['deadlineWarning'] = 'Listing and bidding document show different deadlines. Review the official amendment.'
            if record['location']['basis'] == 'unknown' and document.get('buyerCity'):
                record['location'] = {'city': document['buyerCity'], 'basis': 'buyer'}
        except Exception as error:
            detail_errors += 1
            logging.warning('Detail unavailable for %s: %s', record['id'], type(error).__name__)
            record['detailWarning'] = 'Bidding document could not be refreshed; verify the official source.'
            if old.get('documents'):
                record['documents'] = old['documents']
    return records, {'pagesChecked': pages, 'detailErrors': detail_errors,
                     'detailsChecked': min(detail_limit, len(relevant)), 'detailLimitReached': len(relevant) > detail_limit,
                     'listingComplete': True}


def collect_pitb(client, now):
    records, url, pages, closed_pages = [], SOURCES[1]['url'], 0, 0
    today = datetime.fromisoformat(now).date().isoformat()
    while url and pages < 20:
        items, next_url = parse_pitb(client.get(url))
        logging.info('PITB listing page %s', pages + 1)
        records.extend(items)
        pages += 1
        closed_pages = closed_pages + 1 if all(item['closingAt'] < today for item in items) else 0
        url = next_url
        if closed_pages >= 3:
            break
    return list({r['id']: r for r in records}.values()), {'pagesChecked': pages,
        'listingComplete': False, 'coverage': 'Recent official PITB notices. Coverage is limited to this department; older long-running opportunities may require an extra source check.'}


def parse_press_listing(html):
    soup = BeautifulSoup(html, 'html.parser')
    records = []
    for row in soup.select('table tbody tr'):
        link = row.select_one(f'a[href^="{PRESS_DETAIL}"]')
        if not link:
            continue
        cells = {td.get('data-label'): td for td in row.find_all('td', recursive=False)}
        number = re.fullmatch(PRESS_DETAIL + r'([A-Z]{2}\d{10,14}E?)', link['href'])
        if not number or not {'Tender Details', 'Tender No', 'Status', 'Advertised', 'Closing'} <= cells.keys():
            raise ValueError('PPRA advertisement listing structure changed')
        status = clean(cells['Status'].get_text(' ', strip=True))
        if not status.startswith('Published') or 'Procurement' not in cells['Tender No'].get_text(' ', strip=True):
            continue
        details = cells['Tender Details']
        title = clean(details.strong.get_text(' ', strip=True))
        closing = datetime.strptime(clean(cells['Closing'].get_text(' ', strip=True)), '%b %d, %Y %I:%M %p').replace(tzinfo=PKT)
        published = datetime.strptime(clean(cells['Advertised'].get_text(' ', strip=True)), '%b %d, %Y').date()
        following = row.find_next_sibling('tr')
        office = following.select_one('.cb-rt-grid > div .cb-rt-dv') if following else None
        buyer = clean(office.get_text(' ', strip=True)) if office else 'Buyer not stated'
        ref = details.select_one('.badge.text-muted')
        records.append({
            'id': 'PPRA-' + number[1], 'reference': number[1], 'sourceKey': 'federal-print',
            'portalReference': clean(ref.get_text(' ', strip=True)) if ref else None,
            'title': title, 'buyer': buyer, 'region': 'Federal',
            'sourceUrl': urljoin(PRESS_LIST, link['href']), 'publishedAt': published.isoformat(),
            'closingAt': closing.isoformat(), 'datePrecision': 'time', 'procurementType': 'Official advertisement',
            'amendmentFlag': 'Corrigendum' in status, 'documents': [], 'location': infer_location(title, buyer),
        })
    if not soup.select_one('td[data-label="Tender No"]'):
        raise ValueError('PPRA listing returned no recognizable tender rows')
    next_link = next((a for a in soup.select('a.page-link[href]') if clean(a.get_text()) == 'Next'), None)
    return records, urljoin(PRESS_LIST, next_link['href']) if next_link else None


def parse_press_advertisement(record, html):
    soup = BeautifulSoup(html, 'html.parser')
    heading = soup.find('h1')
    if not heading or record['reference'] not in heading.parent.get_text(' ', strip=True):
        raise ValueError('PPRA detail returned an unexpected tender')
    for link in soup.select('a[href^="/pdf?file="]'):
        if clean(link.get_text(' ', strip=True)) == 'Download Advertisement':
            return safe_url(urljoin(PRESS_LIST, link['href']))
    return None


def collect_press(client, now):
    candidates, seen_pages = {}, set()
    url = PRESS_LIST
    while url and len(seen_pages) < 40:
        if url in seen_pages:
            raise ValueError('PPRA advertisement pagination repeated a page')
        seen_pages.add(url)
        page, next_url = parse_press_listing(client.get(url))
        candidates.update((record['id'], record) for record in page)
        if next_url and (urlsplit(next_url).netloc != urlsplit(PRESS_LIST).netloc
                         or urlsplit(next_url).path != urlsplit(PRESS_LIST).path):
            raise ValueError('Unexpected PPRA advertisement pagination')
        url = next_url
    active = [record for record in candidates.values() if record['closingAt'] > now]
    active.sort(key=lambda record: (record['location']['city'] != 'Lahore',
                                    not bool(classify(record['title'])), record['closingAt']))
    selected = active[:120]
    records, errors = [], 0
    for record in selected:
        try:
            document = parse_press_advertisement(record, client.get(record['sourceUrl']))
            if document:
                record['advertisements'] = [{'url': document, 'sourceUrl': record['sourceUrl'],
                                              'label': 'Official advertisement copy',
                                              'reference': record['reference']}]
                record['documents'] = [{'url': document, 'label': 'Official advertisement copy'}]
                records.append(record)
        except (OSError, ValueError) as error:
            errors += 1
            logging.warning('Advertisement unavailable for %s: %s', record['id'], type(error).__name__)
    if selected and errors == len(selected):
        raise ValueError('All selected PPRA advertisement pages were unavailable')
    return records, {'pagesChecked': len(seen_pages), 'detailsChecked': len(selected), 'detailErrors': errors,
                     'detailLimitReached': len(active) > len(selected) or bool(url), 'listingComplete': False}


def merge_advertisements(tenders):
    # EPADS references are globally assigned. Keep stable shortlist IDs when
    # the same procurement appears in both official sources.
    epads = {item['reference']: item for item in tenders
             if item.get('sourceKey') == 'federal-epads' and item['listed'] and item.get('reference')}
    for item in tenders:
        reference = item.pop('portalReference', None)
        target = epads.get(reference)
        if target and item.get('sourceKey') == 'private-lums' and item['listed']:
            if target.get('buyerDetails', {}).get('organizationName') != item['buyerDetails']['organizationName']:
                continue
            if target.get('closingAt') != item['closingAt']:
                target['deadlineWarning'] = 'EPADS and the issuer document show different deadlines. Check the latest official amendment.'
                item['deadlineWarning'] = target['deadlineWarning']
                continue
            seen = {doc['url'] for doc in target['documents']} | {target['sourceUrl']}
            target['documents'].extend(doc for doc in item['documents'] if doc['url'] not in seen)
            target['buyerDetails'].update(item['buyerDetails'])
            item['canonicalId'] = target['id']
            continue
        if not target or not item.get('advertisements') or not item['listed']:
            continue
        target['advertisements'] = item['advertisements']
        if target.get('closingAt') != item['closingAt']:
            target['deadlineWarning'] = 'EPADS and the advertisement listing show different deadlines. Check the latest official amendment.'
            item['deadlineWarning'] = target['deadlineWarning']
            continue
        item['listed'] = False


def friendly_error(error):
    if isinstance(error, HTTPError):
        return 'Source returned HTTP %s. Previous results retained.' % error.code
    if isinstance(error, (URLError, OSError, TimeoutError)):
        return 'Source connection or TLS verification failed. Previous results retained.'
    return clean(str(error))[:220] + '. Previous results retained.'


def partner_record(source, identity, title, reference=None, published=None, closing=None,
                   procurement_type='Tender', documents=None):
    identifier = hashlib.sha256(identity.casefold().encode()).hexdigest()[:20]
    record = {
        'id': source['key'].upper() + '-' + identifier, 'sourceKey': source['key'],
        'title': title, 'reference': reference, 'buyer': source['name'], 'region': source['region'],
        'buyerType': source['buyerType'], 'sourceUrl': source['url'], 'publishedAt': published,
        'closingAt': closing, 'datePrecision': 'unknown' if not closing else 'date' if len(closing) == 10 else 'time',
        'procurementType': procurement_type, 'amendmentFlag': False,
        'documents': documents or [], 'location': infer_location(title, ''),
    }
    if details := source.get('buyerDetails'):
        record['buyerDetails'] = {'organizationName': source['name'], **details}
        if record['location']['basis'] == 'unknown' and details.get('city'):
            record['location'] = {'city': details['city'], 'basis': 'buyer'}
    return record


def issuer_documents(cell, source_url):
    documents = {}
    host = urlsplit(source_url).hostname
    for link in cell.select('a[href]')[:16]:
        url = urljoin(source_url, link['href'])
        try:
            if urlsplit(url).hostname == host:
                documents.setdefault(safe_url(url), clean(link.get_text(' ', strip=True)) or 'Official document')
        except ValueError:
            continue
    return [{'url': url, 'label': label} for url, label in documents.items()]


def parse_islamic_relief(html, source):
    table = BeautifulSoup(html, 'html.parser').select_one('#tablepress-11')
    if table is None or not table.select_one('th.column-2'):
        raise ValueError('Islamic Relief tender table was not found')
    records = []
    for row in table.select('tbody tr'):
        title_node = row.select_one('td.column-2')
        pack = row.select_one('td.column-4')
        title = clean(title_node.get_text(' ', strip=True)) if title_node else ''
        if not title or pack is None:
            raise ValueError('Islamic Relief tender row is incomplete')
        pack_links = issuer_documents(pack, source['url'])
        documents = issuer_documents(row, source['url'])
        if not documents:
            raise ValueError('Islamic Relief tender document was not found')
        identity = (pack_links or documents)[0]['url']
        records.append(partner_record(source, identity, title, documents=documents))
    return records


def parse_shifa(html, source):
    soup = BeautifulSoup(html, 'html.parser')
    scripts = '\n'.join(script.get_text() for script in soup.select('script:not([src])'))
    array = re.search(r'\bvar\s+tenders\s*=\s*\[(.*?)\]\s*;', scripts, re.S)
    if not array or not soup.select_one('#shifa-tenders'):
        raise ValueError('Shifa tender listing was not found')
    body = array.group(1)
    objects = list(re.finditer(r'\{([^{}]*)\}', body, re.S))
    if body.strip() and not objects:
        raise ValueError('Shifa tender listing could not be parsed')
    records = []
    for item in objects:
        # Read the issuer's string literals without running its scripts.
        fields = {key: ast.literal_eval(value) for key, value in re.findall(
            r"""(?:^|,)\s*(\w+)\s*:\s*('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")""", item[1])}
        if not {'title', 'reference', 'advertised', 'closingDate', 'closingTime', 'viewLink', 'type'} <= fields.keys():
            raise ValueError('Shifa tender row is incomplete')
        published = parse_date(fields['advertised'])
        day, time_text = fields['closingDate'], fields['closingTime']
        if not published or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) or not re.fullmatch(r'\d{2}:\d{2}', time_text):
            raise ValueError('Shifa tender dates could not be read')
        closing = datetime.fromisoformat(day + 'T' + time_text).replace(tzinfo=PKT).isoformat()
        link = fields['viewLink']
        if not re.fullmatch(r'https://new\.brightspyre\.com/jobs/jid/\d+', link):
            raise ValueError('Shifa tender link could not be verified')
        records.append(partner_record(source, fields['reference'], fields['title'], fields['reference'],
                                      published, closing, 'Supplier prequalification' if fields['type'] == 'prequalification' else 'Tender',
                                      [{'url': link, 'label': 'Full procurement notice'}]))
    return records


def parse_iom(html, source):
    soup = BeautifulSoup(html, 'html.parser')
    heading = next((tag for tag in soup.find_all(['h2', 'h3', 'h4'])
                    if clean(tag.get_text(' ', strip=True)).lower() == 'current notices'), None)
    table = heading.find_next('table') if heading else None
    if table is None or table.get('summary') != 'Listing of procurement notices':
        raise ValueError('IOM Pakistan current notices table was not found')
    records = []
    for row in table.select('tbody tr'):
        cells = row.find_all('td', recursive=False)
        if not cells or not cells[0].get_text(strip=True):
            continue
        if len(cells) != 6:
            raise ValueError('IOM Pakistan tender row is incomplete')
        status = clean(cells[5].get_text()).lower()
        if status in ('closed', 'cancelled', 'canceled'):
            continue
        if status not in ('open', 'extended', 're-advertised'):
            raise ValueError('IOM Pakistan tender status could not be read')
        title = clean(next(iter(cells[0].stripped_strings), ''))
        reference, category = (clean(cell.get_text(' ', strip=True)) for cell in cells[1:3])
        published, closing = (parse_date(re.sub(r'(?<=\d)(?:st|nd|rd|th)\b', '', clean(cell.get_text(' ', strip=True)),
                                                flags=re.I)) for cell in cells[3:5])
        if not (title and reference and published and closing):
            raise ValueError('IOM Pakistan tender identity or dates could not be read')
        records.append(partner_record(source, reference, title, reference, published, closing,
                                      category or 'Tender', issuer_documents(cells[0], source['url'])))
    return records


def add_published_email(record, soup, email):
    if soup.find('a', href='mailto:' + email):
        record['buyerDetails']['contactEmail'] = email


def parse_ke(html, source):
    soup = BeautifulSoup(html, 'html.parser')
    table = soup.select_one('.tender-table-wrap > table.def-table')
    if table is None or 'Expiry Date' not in table.get_text(' ', strip=True)[:120]:
        raise ValueError('K-Electric supplier tender table was not found')
    records = []
    for row in table.select(':scope > tbody > tr'):
        cells = row.find_all('td', recursive=False)
        if not cells:
            continue
        if len(cells) != 5:
            raise ValueError('K-Electric tender row is incomplete')
        _, _, reference, title, expiry = [clean(cell.get_text(' ', strip=True)) for cell in cells]
        closing = parse_date(re.sub(r'(?<=\d)(?:st|nd|rd|th)\b', '', expiry, flags=re.I))
        if not (reference and title and closing):
            raise ValueError('K-Electric tender identity or expiry date could not be read')
        documents = issuer_documents(cells[2], source['url']) + issuer_documents(cells[3], source['url'])
        # Some manual tender references cover multiple distinct notices.
        identity = reference if re.fullmatch(r'Doc\d+', reference, re.I) else reference + ' ' + (documents[0]['url'] if documents else title)
        record = partner_record(source, identity, title, reference, closing=closing, documents=documents)
        add_published_email(record, soup, 'ariba.helpdesk@ke.com.pk')
        records.append(record)
    return records


def parse_lums(html, source):
    soup = BeautifulSoup(html, 'html.parser')
    cards = {}
    for link in soup.select('.field--name-body .row .col-md-4 a[href]'):
        url = urljoin(source['url'], link['href'])
        address = urlsplit(url)
        upload = re.match(r'/sites/default/files/(\d{4}-\d{2})/.+\.pdf$', address.path, re.I)
        if not upload or address.hostname not in ('lums.edu.pk', 'sahsol.lums.edu.pk'):
            continue
        card = link.find_parent(class_='col-md-4')
        title = clean(card.get_text(' ', strip=True))
        if not title:
            continue
        number = re.match(r'^(\d+)\s+', title)
        # Use the listing's own tender number as the stable key when it is available.
        identity = number[1] if number else address.path
        label = title[number.end():] if number else title
        documents = [{'url': safe_url(url), 'label': 'Official tender document'}]
        if identity in cards:
            raise ValueError('LUMS tender listing repeats a notice identity')
        cards[identity] = (upload[1], partner_record(source, identity, label, number[1] if number else None, documents=documents))
    if not cards:
        raise ValueError('LUMS tender document listing was not found')
    return [record for _, record in sorted(cards.values(), key=lambda item: item[0], reverse=True)[:16]]


def lums_document_fields(text):
    fields = {}
    header = re.search(r'\bTENDER\s+NO\.?\s*(LUMS/\d+/\d{4})\s+DATED:\s*(\d{1,2}\.\d{1,2}\.\d{4})', text, re.I)
    if header:
        fields['reference'] = header[1].upper()
        fields['publishedAt'] = datetime.strptime(header[2], '%d.%m.%Y').date().isoformat()
    submission = re.search(r'\bLast Date for submission of bids\s*:?\s*(\d{1,2}/\d{1,2}/\d{4})'
                           r'(?:\s*(?:till|at)\s*(\d{1,2}:\d{2}\s*[AP]M)\b)?', text, re.I)
    if submission:
        day = datetime.strptime(submission[1], '%d/%m/%Y')
        if submission[2]:
            at = datetime.strptime(re.sub(r'\s+', '', submission[2]).upper(), '%I:%M%p')
            day = day.replace(hour=at.hour, minute=at.minute, tzinfo=PKT)
            fields.update(closingAt=day.isoformat(), datePrecision='time')
        else:
            fields.update(closingAt=day.date().isoformat(), datePrecision='date')
        fields['deadlineBasis'] = 'Official tender document, page 1'
    return fields


def lums_epads_fields(cover, text, page_number):
    listing = re.search(r'https://epads\.gov\.pk/opportunities/federal/procurements/(\d+)\b', text)
    deadline = re.search(r'\bsubmitted\s+through\s+EPADS v2\.0\s+on or before\s+(' + DATE_PATTERN + ')', text, re.I)
    if not listing or not deadline or not (closing := parse_date(deadline[1])):
        return {}
    published = re.search(r'^([A-Za-z]+ \d{1,2}, \d{4})\s*$', cover, re.M)
    fields = {'reference': 'P' + listing[1], 'closingAt': closing, 'datePrecision': 'time',
              'deadlineBasis': f'Official tender document, PDF page {page_number}', 'portalUrl': listing[0]}
    if published:
        fields['publishedAt'] = parse_date(published[1])
    contact = re.search(r'Phone:\s*([+\d][\d -]+),\s*Email:\s*([a-z0-9._%+-]+@lums\.edu\.pk)\b', cover, re.I)
    if contact:
        fields['contact'] = {'contactLabel': 'Tender procurement contact', 'contactPhone': clean(contact[1]), 'contactEmail': contact[2]}
    return fields


def parse_uol(html, source):
    soup = BeautifulSoup(html, 'html.parser')
    if not any('University of Lahore Vendor Portal' in tag.get_text(' ', strip=True) for tag in soup.find_all('h1')):
        raise ValueError('University of Lahore vendor portal invitation was not found')
    record = partner_record(source, 'it-vendor-registration', 'Vendor registration for IT equipment, networking and software',
                            procurement_type='Vendor registration')
    add_published_email(record, soup, 'tender@its.uol.edu.pk')
    contact = soup.find('a', href='tel:+9242111865865')
    if contact:
        record['buyerDetails']['contactPhone'] = clean(contact.get_text(' ', strip=True))
    return [record]


BRIGHTSPYRE_PROCUREMENT_TITLE = re.compile(
    r'\b(?:request for (?:quotations?|proposals?|bids?)|invitation (?:for|to) (?:quotations?|bids?|tender)'
    r'|(?:call for |tender )?expression of interest|tender invitation|(?:supply|procurement) of'
    r'|pre[ -]?qualification of (?:suppliers|vendors))\b|^(?:RFQ|RFP|EOI|tender)\b', re.I)
BRIGHTSPYRE_PROCUREMENT_TEXT = re.compile(
    r'\btender (?:no\.?|reference(?: number)?)\s*:'
    r'|\b(?:submit|submission of)\s+(?:(?:your|their|a|sealed|financial|technical)\s+)*(?:bids?|quotations?|proposals?)\b'
    r'|\binvites?\s+(?:qualified |eligible |experienced )?(?:suppliers|vendors|firms)\b', re.I)


def parse_brightspyre(html, source):
    soup = BeautifulSoup(html, 'html.parser')
    total = next((int(match[1]) for label in soup.select('.font-twenty')
                  if (match := re.fullmatch(r'(\d+)\s+openings?', clean(label.get_text(' ', strip=True)), re.I))), None)
    cards = soup.select('[typeof="JobPosting"]')
    if total is None or (total > 0 and not cards):
        raise ValueError('BrightSpyre tender listing could not be read')
    records = {}
    for card in cards:
        def field(name):
            node = card.select_one('[property="' + name + '"]')
            return clean(node.get_text(' ', strip=True)) if node else ''

        if field('occupationalCategory').casefold() != 'tender':
            continue
        link = card.select_one('[property="title"] a.title-job[href]')
        title = re.sub(r'^Title:\s*', '', clean(link.get_text(' ', strip=True)), flags=re.I) if link else ''
        summary = field('description')
        if re.search(r'\b(?:vacanc(?:y|ies)|job openings?|career opportunities|job advertisements?)\b', title, re.I):
            continue
        if not (BRIGHTSPYRE_PROCUREMENT_TITLE.search(title) or
                (field('employmentType').casefold() == 'tender' and BRIGHTSPYRE_PROCUREMENT_TEXT.search(summary))):
            continue
        url = urlsplit(urljoin(source['url'], link['href'])) if link else None
        buyer = field('hiringOrganization').strip(' ,')
        if not url or url.hostname != urlsplit(source['url']).hostname or not re.fullmatch(r'/jobs/[A-Za-z0-9_-]+', url.path) or not buyer:
            raise ValueError('BrightSpyre procurement post is missing a buyer or source link')
        identity = url.path.rsplit('/', 1)[-1]
        closing = parse_date(field('validThrough'))
        if not closing:
            raise ValueError('BrightSpyre procurement post is missing its advertised deadline')
        published = parse_date(field('datePosted'))
        evidence = title + ' ' + summary
        kind = ('RFQ' if re.search(r'\b(?:RFQ|(?:request|invitation) for quotations?)\b', evidence, re.I) else
                'RFP' if re.search(r'\b(?:RFP|request for proposals?)\b', evidence, re.I) else
                'EOI' if re.search(r'\b(?:EOI|expression of interest)\b', title, re.I) else 'Tender')
        record = partner_record({**source, 'name': buyer, 'buyerType': None}, identity, title,
                                published=published, closing=closing, procurement_type=kind)
        record['sourceUrl'] = safe_url(url._replace(query='', fragment='').geturl())
        location = infer_location(title, field('addressLocality'))
        if location['basis'] == 'buyer':
            location['basis'] = 'source'
        record['location'] = location
        if re.search(r'\b(?:international|local) NGO\b|\bnon[ -]?(?:governmental|profit) organi[sz]ation\b', summary, re.I):
            record['buyerType'] = 'ngo'
        elif re.search(r'\b(?:pvt\.?\)?|private)\s*(?:ltd\.?|limited)\b', buyer, re.I):
            record['buyerType'] = 'private'
        else:
            record.pop('buyerType')
        # BrightSpyre post identifiers are case-sensitive.
        record['id'] = 'BRIGHTSPYRE-TENDERS-' + hashlib.sha256(identity.encode()).hexdigest()[:20]
        records[identity] = record
    complete = total == len(cards) and soup.select_one('.pagination a[href]') is None
    return list(records.values()), {'pagesChecked': 1, 'listingComplete': complete}


PARTNER_PARSERS = {'ngo-islamic-relief': parse_islamic_relief, 'ngo-shifa': parse_shifa, 'un-iom': parse_iom,
                   'private-ke': parse_ke, 'private-lums': parse_lums, 'private-uol': parse_uol}


def collect_partner(client, source, db=None):
    records = PARTNER_PARSERS[source['key']](client.get(source['url']), source)
    if len({record['id'] for record in records}) != len(records):
        raise ValueError('Procurement listing contains duplicate notice identities')
    metadata = {'pagesChecked': 1, 'listingComplete': True}
    if source['key'] == 'private-lums':
        errors = 0
        for record in records:
            document = record['documents'][0]['url']
            try:
                pdf = PdfReader(BytesIO(client.get_pdf(document)))
                cover = pdf.pages[0].extract_text()
                fields = lums_document_fields(cover)
                if not fields and cover.lstrip().startswith('Standard Bidding Document'):
                    for page_number, page in enumerate(pdf.pages[1:3], start=2):
                        fields = lums_epads_fields(cover, clean(page.extract_text()), page_number)
                        if fields:
                            break
                if not fields.get('closingAt'):
                    raise ValueError('No submission deadline found in the checked pages')
                if portal := fields.pop('portalUrl', None):
                    record['documents'].append({'url': safe_url(portal), 'label': 'EPADS procurement notice'})
                    record['portalReference'] = fields['reference']
                if contact := fields.pop('contact', None):
                    record['buyerDetails'].update(contact, contactSourceUrl=document)
                record.update(fields)
            except Exception as error:
                errors += 1
                logging.warning('LUMS document could not be checked for %s: %s', record['id'], type(error).__name__)
                previous = db.execute('SELECT payload FROM notices WHERE id=?', (record['id'],)).fetchone() if db else None
                old = json.loads(previous['payload']) if previous else {}
                if old.get('documents', [])[:1] == record['documents'][:1]:
                    record.update({key: old[key] for key in ('closingAt', 'datePrecision', 'deadlineBasis', 'publishedAt', 'reference', 'portalReference') if key in old})
                    record['documents'] = old['documents']
                    if old.get('buyerDetails'):
                        record['buyerDetails'] = old['buyerDetails']
                record['detailWarning'] = 'Tender document deadline could not be verified on this check. Open the original document.'
        metadata.update(detailsChecked=len(records), detailErrors=errors)
    return records, metadata


def preserve_buyer_type(item):
    if item.get('buyerType') or item.get('sourceKey') not in ('federal-epads', 'federal-print', 'punjab-pitb'):
        return
    issuer = clean(item.get('buyer')).casefold()
    for name, key in (
        ('lahore university of management sciences', 'private-lums'),
        ('the university of lahore', 'private-uol'),
        ('university of lahore', 'private-uol'),
        ('k-electric', 'private-ke'),
        ('k-electric limited', 'private-ke'),
    ):
        if issuer == name or issuer.startswith(name + ' ('):
            source = next(source for source in SOURCES if source['key'] == key)
            item.update(buyerType='private', buyerDetails={'organizationName': source['name'], **source['buyerDetails']})
            return
    item['buyerType'] = 'government'


def publish_feed(db, data_dir, now):
    sources = [json.loads(row['payload']) for row in db.execute('SELECT payload FROM source_state ORDER BY source_key')]
    source_map = {item['key']: item for item in sources}
    changes = {}
    for row in db.execute('SELECT notice_id,recorded_at,fields FROM changes WHERE recorded_at>=? ORDER BY id DESC',
                          ((datetime.fromisoformat(now) - timedelta(days=30)).isoformat(),)):
        changes.setdefault(row['notice_id'], []).append({'recordedAt': row['recorded_at'], 'fields': json.loads(row['fields'])})
    tenders = []
    for row in db.execute('SELECT payload,listed FROM notices'):
        item = json.loads(row['payload'])
        preserve_buyer_type(item)
        item['listed'] = bool(row['listed'])
        item['sourceName'] = source_map[item['sourceKey']]['name']
        item['sourceStatus'] = source_map[item['sourceKey']]['status']
        item['changes'] = changes.get(item['id'], [])[:5]
        tenders.append(item)
    merge_advertisements(tenders)
    feed = {'schemaVersion': 1, 'generatedAt': now,
            'schedule': {'time': f'{OFFICIAL_RUN_HOUR:02}:00', 'timezone': PKT.key, 'frequency': 'daily'},
            'coverageNote': 'Government, selected private sector, NGO and UN notices and selected advertisement copies. See Sources for coverage and freshness.',
            'sources': sources, 'tenders': tenders}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='newspaper_pilot'").fetchone():
        pilot = db.execute('SELECT start_date FROM newspaper_pilot WHERE id=1').fetchone()
        if pilot:
            start = datetime.fromisoformat(pilot['start_date']).date()
            today = datetime.fromisoformat(now).astimezone(PKT).date()
            daily = {}
            for row in db.execute('SELECT day,payload FROM newspaper_daily'):
                daily.setdefault(row['day'], []).append(json.loads(row['payload']))
            days = []
            for index in range(7):
                day = (start + timedelta(days=index)).isoformat()
                editions = daily.get(day, [])
                days.append({'date': day, 'expectedEditions': 5,
                             'completeEditions': sum(item['status'] == 'connected' for item in editions),
                             'partialEditions': sum(item['status'] == 'partial' for item in editions),
                             'unavailableEditions': sum(item['status'] == 'unavailable' for item in editions) + (5 - len(editions) if day <= today.isoformat() else 0),
                             'candidates': sum(item['count'] for item in editions),
                             'pagesProcessed': sum(item['pagesProcessed'] for item in editions)})
            feed['pilot'] = {'startDate': start.isoformat(), 'endDate': (start + timedelta(days=6)).isoformat(),
                             'status': 'complete' if today > start + timedelta(days=6) else 'running',
                             'daysCollected': len(daily), 'daysExpected': 7, 'days': days,
                             'coverageNote': 'Three newspapers: Dawn national/Lahore/Islamabad pages, Jang Lahore/Rawalpindi and Express Lahore/Islamabad. Free local OCR; no uploads. Processing counts are not a guarantee that every ad was detected.'}
            feed['coverageNote'] = 'Government, selected private sector, NGO and UN notices plus the three-newspaper pilot. See Sources for coverage and freshness.'
    atomic_write(data_dir / 'feed.json', json.dumps(feed, ensure_ascii=False, separators=(',', ':')))
    return feed


def run(data_dir, detail_limit=120):
    os.umask(0o077)
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (data_dir / 'collector.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'skipped': 'another collection is already running'}
        db = connect_db(data_dir / 'tenders.sqlite3')
        client, now, connected = Client(data_dir / 'raw'), iso_now(), 0
        for source in SOURCES:
            old = db.execute('SELECT payload FROM source_state WHERE source_key=?', (source['key'],)).fetchone()
            state = {**source, 'lastAttemptAt': iso_now(), 'lastSuccessAt': json.loads(old['payload']).get('lastSuccessAt') if old else None}
            try:
                if source['key'] == 'punjab-central':
                    # Probe only: no claims of full Punjab coverage until its schema is verified.
                    client.get(source['url'])
                    state.update(status='pending', error='The portal is reachable; its notices are not included yet.', count=0)
                else:
                    if source['key'] == 'federal-epads':
                        records, metadata = collect_federal(client, db, now, detail_limit)
                    elif source['key'] == 'federal-print':
                        records, metadata = collect_press(client, now)
                    elif source['key'] == 'brightspyre-tenders':
                        records, metadata = parse_brightspyre(client.get(source['url']), source)
                    elif source['key'] in PARTNER_PARSERS:
                        records, metadata = collect_partner(client, source, db)
                    else:
                        records, metadata = collect_pitb(client, now)
                    with db:
                        update_records(db, records, now, metadata['listingComplete'], source['key'])
                    state.update(metadata, status='connected', count=len(records), lastSuccessAt=iso_now())
                    connected += 1
            except Exception as error:
                logging.exception('Collection failed for %s', source['key'])
                retained = db.execute('SELECT COUNT(*) FROM notices WHERE source_key=?', (source['key'],)).fetchone()[0]
                state.update(status='unavailable', error=friendly_error(error), count=retained)
            with db:
                db.execute('INSERT INTO source_state(source_key,payload) VALUES(?,?) ON CONFLICT(source_key) DO UPDATE SET payload=excluded.payload', (source['key'], json.dumps(state, ensure_ascii=False)))
        with db:
            feed = publish_feed(db, data_dir, iso_now())
        # Raw public source responses are private audit inputs, retained for 14 days.
        cutoff = time.time() - 14 * 86400
        for path in (data_dir / 'raw').glob('*.html'):
            if path.stat().st_mtime < cutoff:
                path.unlink()
        db.close()
        return {'generatedAt': feed['generatedAt'], 'records': len(feed['tenders']),
                'connectedSources': connected, 'sources': [{'key': s['key'], 'status': s['status'], 'count': s['count']} for s in feed['sources']]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=Path(__file__).resolve().parent / 'data')
    parser.add_argument('--detail-limit', type=int, default=120)
    parser.add_argument('--scheduled', action='store_true', help='Run only at 06:00 Asia/Karachi from hourly cron')
    arguments = parser.parse_args()
    if arguments.scheduled and not scheduled_hour((OFFICIAL_RUN_HOUR,)):
        raise SystemExit(0)
    configure_logging(arguments.data_dir / 'official-cron.log' if arguments.scheduled else None)
    if arguments.scheduled:
        logging.info('Scheduled official collection started at %s', iso_now())
    result = run(arguments.data_dir, max(0, min(arguments.detail_limit, 250)))
    summary = json.dumps(result)
    if arguments.scheduled:
        logging.info('%s', summary)
    print(summary)
    if result.get('connectedSources') == 0 and not result.get('skipped'):
        raise SystemExit(1)
