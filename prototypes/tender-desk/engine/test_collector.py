import fcntl
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from collector import (classify, connect_db, infer_location, lums_document_fields, lums_epads_fields, merge_advertisements, parse_brightspyre, parse_date, parse_federal, parse_iom,
                       parse_islamic_relief, parse_ke, parse_pitb, parse_sbd, parse_shifa, parse_timer_deadline, parse_uol,
                       preserve_buyer_type, publish_feed, run, safe_url, update_records, SOURCES)


class CollectorTests(unittest.TestCase):
    def test_relative_deadline_is_not_invented(self):
        self.assertIsNone(parse_date('2h 4m Left'))
        self.assertEqual(parse_date('Wednesday, November 18, 2026 03:30 PM'), '2026-11-18T15:30:00+05:00')

    def test_collection_skips_when_the_existing_worker_holds_the_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            with (data_dir / 'collector.lock').open('w') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(run(data_dir), {'skipped': 'another collection is already running'})
                self.assertFalse((data_dir / 'feed.json').exists())

    def test_federal_listing_uses_full_title_and_stable_reference(self):
        html = '''<table><tbody><tr><td>1</td><td>
        <a href="/opportunities/federal/procurements/123"><span title="Supply of laptops and monitors">Supply of lap...</span></a>
        <span title="Lahore regional buyer">Buyer</span><span>P123</span></td>
        <td>Published On: Tuesday, November 17, 2026 09:00 AM Closing On: 2h 4m Left</td>
        <td>Goods</td></tr></tbody></table><ul class="pagination"><a href="/?page=3">3</a></ul>'''
        records, pages = parse_federal(html)
        self.assertEqual(pages, 3)
        self.assertEqual(records[0]['title'], 'Supply of laptops and monitors')
        self.assertEqual(records[0]['buyer'], 'Lahore regional buyer')
        self.assertIsNone(records[0]['closingAt'])
        self.assertEqual(records[0]['id'], 'EPADS-P123')

    def test_date_only_pitb_values_do_not_become_fake_times(self):
        html = '''<table><tbody><tr><td class="views-field-title">Supply of tablets</td>
        <td class="views-field-field-tenderfile"><a href="/system/files?file=notice.pdf">PDF</a></td>
        <td><time datetime="2026-11-17T12:00:00Z">Nov 17, 2026</time></td>
        <td><time datetime="2026-11-18T12:00:00Z">Nov 18, 2026</time></td></tr></tbody></table>'''
        records, _ = parse_pitb(html)
        self.assertEqual(records[0]['closingAt'], '2026-11-18')
        self.assertEqual(records[0]['datePrecision'], 'date')
        self.assertEqual(records[0]['location']['basis'], 'buyer')

    def test_document_deadline_is_submission_not_opening(self):
        html = '''<section id="nit-doc"><p>Submit on or before <b>Wednesday, November 18, 2026 03:00 PM</b>.
        Open on Wednesday, November 18, 2026 03:30 PM.</p><p>Buyer address, Lahore</p></section>'''
        self.assertEqual(parse_sbd(html)['documentDeadline'], '2026-11-18T15:00:00+05:00')

    def test_official_countdown_epoch_is_read_without_executing_script(self):
        self.assertEqual(parse_timer_deadline('<script>showBiddingTimer("1794921120", "0");</script>'), '2026-11-17T18:12:00+05:00')
        self.assertIsNone(parse_timer_deadline('<p>2h Left</p>'))

    def test_location_distinguishes_title_and_buyer(self):
        self.assertEqual(infer_location('CCTV supply in Multan', 'Lahore buyer'), {'city': 'Multan', 'basis': 'title'})
        self.assertEqual(infer_location('Supply of computers', 'Lahore buyer')['basis'], 'buyer')
        self.assertEqual(infer_location('Network across Pakistan', 'Lahore buyer')['city'], 'Multiple locations')

    def test_keyword_matching_is_explainable_and_not_a_percentage(self):
        self.assertEqual(classify('Purchase of CCTV cameras')[0], {'category': 'CCTV', 'keyword': 'CCTV'})
        self.assertEqual(classify('Repair of office furniture'), [])
        self.assertEqual(classify('Stone masonry work at 132KV T/Line under upgradation of GSO Network'), [])
        self.assertEqual(classify('Procurement of Computer Based Interlocking (CBI) signaling system Items'), [])
        self.assertEqual(classify('Procurement of SWITCH LBS 11KV SF6 insulated polemount'), [])
        self.assertEqual(classify('Tender for core switch'), [{'category': 'Networking', 'keyword': 'switch'}])

    def test_crm_tenders_match_software(self):
        self.assertEqual(classify('Request for Proposal for Development of AI Based Markaz CRM for IT Industry'),
                         [{'category': 'Software', 'keyword': 'CRM'}])
        self.assertEqual(classify('Implementation of a customer relationship management system'),
                         [{'category': 'Software', 'keyword': 'customer relationship management'}])

    def test_source_urls_reject_internal_and_script_targets(self):
        for url in ('http://epads.gov.pk/', 'https://127.0.0.1/', 'https://epads.gov.pk.evil.test/', 'javascript:alert(1)', 'https://epads.gov.pk:8443/'):
            with self.assertRaises(ValueError):
                safe_url(url)

    def test_iom_lists_open_notices_and_keeps_date_only_deadlines(self):
        source = next(source for source in SOURCES if source['key'] == 'un-iom')
        html = '''<h3>Current Notices</h3><table summary="Listing of procurement notices"><tbody>
        <tr><td><p>Supply of laptops</p><ul><li><a href="/files/rfq.pdf">RFQ Document</a></li>
        <li><a href="https://elsewhere.example/notice">Untrusted link</a></li></ul></td>
        <td>RFQ 123</td><td>Goods</td><td>16th Nov 2026</td><td>30th Nov 2026</td><td>OPEN</td></tr>
        <tr><td>Office setup</td><td>RFQ 124</td><td>Goods</td><td>16th Nov 2026</td><td>20th Nov 2026</td><td>CLOSED</td></tr>
        </tbody></table>'''
        record, = parse_iom(html, source)
        self.assertEqual(record['title'], 'Supply of laptops')
        self.assertEqual(record['buyerType'], 'un')
        self.assertEqual(record['closingAt'], '2026-11-30')
        self.assertEqual(record['datePrecision'], 'date')
        self.assertEqual(record['documents'], [{'label': 'RFQ Document', 'url': 'https://pakistan.iom.int/files/rfq.pdf'}])
        self.assertEqual(parse_iom(html.replace('Supply of laptops', 'Laptop supply'), source)[0]['id'], record['id'])
        with self.assertRaises(ValueError):
            parse_iom(html.replace('OPEN', 'Unknown status'), source)

    def test_brightspyre_admits_procurement_posts_and_excludes_job_listings(self):
        source = next(source for source in SOURCES if source['key'] == 'brightspyre-tenders')

        def card(identity, title, category, kind='Tender', summary=''):
            return f'''<article typeof="JobPosting">
              <div property="title"><a class="title-job" href="/jobs/{identity}">{title}</a></div>
              <span property="hiringOrganization"><span property="name">Example NGO</span></span>
              <span property="occupationalCategory">{category}</span><span property="employmentType">{kind}</span>
              <span property="datePosted">2026-11-29</span><span property="validThrough">2026-12-05</span>
              <span property="addressLocality">Lahore</span><p property="description">{summary}</p>
            </article>'''

        html = ('<span class="font-twenty">4 openings</span>' +
                card('AbC25', 'RFQ for laptops', 'Tender', summary='We are an international NGO.') +
                card('abC25', 'Construction of a water tank', 'Tender', summary='Reference No: Tender No: EXAMPLE-01') +
                card('jobs01', 'Procurement Officer', 'Purchasing &amp; Procurement', 'Full time', 'Experience working with tenders and RFQs.') +
                card('jobs02', 'Procurement assistant', 'Tender', summary='Experience working with tenders and RFQs.'))
        records, metadata = parse_brightspyre(html, source)
        self.assertEqual(metadata, {'pagesChecked': 1, 'listingComplete': True})
        self.assertEqual([record['procurementType'] for record in records], ['RFQ', 'Tender'])
        self.assertEqual(len({record['id'] for record in records}), 2)
        self.assertEqual(records[0]['buyer'], 'Example NGO')
        self.assertEqual(records[0]['buyerType'], 'ngo')
        self.assertEqual(records[0]['sourceUrl'], 'https://apprenticeship.brightspyre.com/jobs/AbC25')
        self.assertEqual(records[0]['closingAt'], '2026-12-05')
        self.assertEqual(records[0]['datePrecision'], 'date')
        self.assertEqual(records[0]['location'], {'city': 'Lahore', 'basis': 'source'})
        self.assertFalse(parse_brightspyre(html.replace('4 openings', '20 openings'), source)[1]['listingComplete'])
        self.assertEqual(parse_brightspyre('<span class="font-twenty">0 openings</span>', source)[0], [])
        with self.assertRaises(ValueError):
            parse_brightspyre('<h1>Temporarily unavailable</h1>', source)

    def test_ngo_sources_preserve_exact_and_unknown_deadlines(self):
        source = next(source for source in SOURCES if source['key'] == 'ngo-islamic-relief')
        html = '''<table id="tablepress-11"><thead><tr><th class="column-2">Procurement</th></tr></thead>
        <tbody><tr><td class="column-2">Laptops in Lahore</td><td class="column-4">
        <a href="/files/2026/11/laptops.pdf">Tender pack</a></td></tr></tbody></table>'''
        record, = parse_islamic_relief(html, source)
        self.assertEqual(record['buyerType'], 'ngo')
        self.assertIsNone(record['closingAt'])
        self.assertEqual(record['datePrecision'], 'unknown')
        self.assertEqual(record['location'], {'city': 'Lahore', 'basis': 'title'})
        source = next(source for source in SOURCES if source['key'] == 'ngo-shifa')
        html = '''<div id="shifa-tenders"></div><script>var tenders = [{type: 'prequalification',
          title: 'IT equipment vendor registration', reference: 'REF-123', advertised: '5 November 2026',
          closingDate: '2026-12-10', closingTime: '11:00', viewLink: 'https://new.brightspyre.com/jobs/jid/123'
        }];</script>'''
        record, = parse_shifa(html, source)
        self.assertEqual(record['procurementType'], 'Supplier prequalification')
        self.assertEqual(record['closingAt'], '2026-12-10T11:00:00+05:00')
        with self.assertRaises(ValueError):
            parse_shifa(html.replace('closingDate:', 'unexpectedField:'), source)

    def test_private_tender_contact_is_from_the_issuer_and_deadline_retains_its_precision(self):
        source = next(source for source in SOURCES if source['key'] == 'private-ke')
        html = '''<a href="mailto:ariba.helpdesk@ke.com.pk">Supplier helpdesk</a>
        <div class="tender-table-wrap"><table class="def-table"><thead><tr><th>Expiry Date</th></tr></thead><tbody>
        <tr><td>1</td><td>P2P</td><td><a href="/notice.pdf">Doc123</a></td>
        <td>Annual contract for printer toner cartridges</td><td>2nd December 2026</td></tr></tbody></table></div>'''
        record, = parse_ke(html, source)
        self.assertEqual(record['buyerType'], 'private')
        self.assertEqual(record['closingAt'], '2026-12-02')
        self.assertEqual(record['datePrecision'], 'date')
        self.assertEqual(record['buyerDetails']['contactSourceUrl'], source['url'])
        self.assertEqual(record['buyerDetails']['contactEmail'], 'ariba.helpdesk@ke.com.pk')
        self.assertEqual(record['documents'][0]['url'], 'https://ke.com.pk/notice.pdf')
        self.assertEqual(record['location']['basis'], 'buyer')
        self.assertNotIn('contactEmail', parse_ke(html.replace('mailto:', 'file:'), source)[0]['buyerDetails'])

    def test_lums_uses_the_submission_deadline_instead_of_bid_opening(self):
        fields = lums_document_fields('''TENDER NO. LUMS/320/2026 DATED: 19.11.2026
        Last Date for submission of bids 2/12/2026 till 03:00 Pm
        Opening of bids 2/12/2026 at 03:30 Pm''')
        self.assertEqual(fields['reference'], 'LUMS/320/2026')
        self.assertEqual(fields['publishedAt'], '2026-11-19')
        self.assertEqual(fields['closingAt'], '2026-12-02T15:00:00+05:00')
        self.assertEqual(fields['deadlineBasis'], 'Official tender document, page 1')
        self.assertNotIn('closingAt', lums_document_fields('Opening of bids 2/12/2026 at 03:30 Pm'))

    def test_uol_vendor_registration_remains_distinct_from_a_dated_tender(self):
        source = next(source for source in SOURCES if source['key'] == 'private-uol')
        html = '''<h1><span>Welcome to</span> <span>the University of Lahore Vendor Portal</span></h1>
        <a href="mailto:tender@its.uol.edu.pk">Tender office</a>'''
        record, = parse_uol(html, source)
        self.assertEqual(record['procurementType'], 'Vendor registration')
        self.assertIsNone(record['closingAt'])
        self.assertEqual(record['buyerDetails']['contactEmail'], 'tender@its.uol.edu.pk')

    def test_private_issuer_keeps_its_type_on_an_epads_listing(self):
        item = {'sourceKey': 'federal-epads', 'buyer': 'Lahore University of Management Sciences (LUMS)'}
        preserve_buyer_type(item)
        self.assertEqual(item['buyerType'], 'private')
        self.assertEqual(item['buyerDetails']['organizationName'], 'Lahore University of Management Sciences')
        fields = lums_epads_fields('November 17, 2026\nPhone: +92-42-555-0100, Email: procurement@lums.edu.pk',
            'https://epads.gov.pk/opportunities/federal/procurements/190206 bids must be submitted through EPADS v2.0 on or before Friday, December 18, 2026 03:00 PM.',
            3)
        self.assertEqual(fields['reference'], 'P190206')
        self.assertEqual(fields['closingAt'], '2026-12-18T15:00:00+05:00')
        self.assertEqual(fields['contact']['contactEmail'], 'procurement@lums.edu.pk')
        item.update(id='EPADS-P190206', reference='P190206', listed=True, closingAt=fields['closingAt'],
                    sourceUrl=fields['portalUrl'], documents=[])
        issuer = {'id': 'PRIVATE-LUMS-317', 'sourceKey': 'private-lums', 'portalReference': 'P190206',
                  'listed': True, 'closingAt': fields['closingAt'],
                  'documents': [{'url': 'https://lums.edu.pk/file.pdf'}],
                  'buyerDetails': {**item['buyerDetails'], **fields['contact']}}
        merge_advertisements([item, issuer])
        self.assertTrue(issuer['listed'])
        self.assertEqual(issuer['canonicalId'], item['id'])
        self.assertEqual(item['documents'], [{'url': 'https://lums.edu.pk/file.pdf'}])

    def test_amendments_and_last_good_records_survive_republication(self):
        with tempfile.TemporaryDirectory() as directory:
            db = connect_db(Path(directory) / 'test.sqlite3')
            old = {'id': 'EPADS-P1', 'sourceKey': 'federal-epads', 'title': 'Laptops', 'closingAt': '2026-11-20', 'datePrecision': 'date', 'amendmentFlag': False}
            update_records(db, [old], '2026-11-17T06:00:00+05:00', True, 'federal-epads')
            newer = {**old, 'closingAt': '2026-11-25', 'amendmentFlag': True}
            update_records(db, [newer], '2026-11-18T06:00:00+05:00', True, 'federal-epads')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM notices').fetchone()[0], 1)
            changes = json.loads(db.execute('SELECT fields FROM changes').fetchone()[0])
            self.assertEqual(changes['closingAt']['before'], '2026-11-20')
            self.assertEqual(changes['closingAt']['after'], '2026-11-25')
            for source in SOURCES:
                state = {**source, 'status': 'unavailable', 'count': 0}
                db.execute('INSERT INTO source_state VALUES(?,?)', (source['key'], json.dumps(state)))
            feed = publish_feed(db, Path(directory), '2026-11-19T06:00:00+05:00')
            self.assertEqual(len(feed['tenders']), 1)
            self.assertEqual(feed['tenders'][0]['sourceStatus'], 'unavailable')
            self.assertEqual(feed['tenders'][0]['firstSeenAt'], '2026-11-17T06:00:00+05:00')
            self.assertEqual(feed['tenders'][0]['closingAt'], '2026-11-25')
            db.close()


if __name__ == '__main__':
    unittest.main()
