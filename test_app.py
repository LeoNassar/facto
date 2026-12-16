from __future__ import annotations

import copy
import base64
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader

from core import DEFAULT_COMPANY, Store, calculate, specimen, today

HERE = Path(__file__).resolve().parent
COMPANY = {**DEFAULT_COMPANY, 'name': 'Entreprise de test - fictive', 'legal_form': 'SAS', 'capital': '5 000 €',
           'address': '12 rue de Test', 'postcode': '75011', 'city': 'Paris', 'siren': '123456789',
           'siret': '12345678900011', 'vat_number': 'FR32123456789', 'registration': 'RCS Paris 123 456 789'}
CLIENT = {'name': 'Client de test - fictif', 'type': 'business', 'address': '8 avenue du Test', 'postcode': '69002',
          'city': 'Lyon', 'siren': '987654321', 'vat_number': 'FR32987654321', 'vat_liable': True}


def example():
    return {'date': today(), 'due_date': (date.fromisoformat(today()) + timedelta(days=30)).isoformat(),
            'valid_until': (date.fromisoformat(today()) + timedelta(days=30)).isoformat(), 'service_date': today(),
            'client': copy.deepcopy(CLIENT), 'items': [
                {'description': 'Prestation de conception', 'quantity': '1', 'unit_price': '850', 'vat': '20', 'discount': '0'},
                {'description': 'Création de visuels', 'quantity': '6', 'unit_price': '75', 'vat': '20', 'discount': '10'},
                {'description': 'Accompagnement', 'quantity': '2', 'unit_price': '65', 'vat': '20', 'discount': '0'}]}


class FactoTests(unittest.TestCase):
    def setUp(self):
        self.home = HERE / '.test-temp'
        self.home.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=self.home)
        self.store = Store(Path(self.temp.name))
        self.store.save_company(COMPANY)
        # Retain coverage of existing counter-based documents and migrations.
        self.store.save_numbering({'invoice_format': 'sequence'})

    def tearDown(self):
        assert Path(self.temp.name).resolve().is_relative_to(self.home.resolve())
        self.temp.cleanup()

    def invoice(self, value=None):
        return self.store.new('invoice', value or example())

    def test_exact_vat_discount_and_rounding(self):
        rows, totals = calculate(example()['items'])
        self.assertEqual(totals['net_cents'], 138500)
        self.assertEqual(totals['vat_cents'], 27700)
        self.assertEqual(totals['total_cents'], 166200)
        self.assertEqual(totals['discount_cents'], 4500)
        _, tiny = calculate([{'quantity': '0.5', 'unit_price': '0.01', 'vat': '20'}, {'quantity': '1', 'unit_price': '0.05', 'vat': '10'}])
        self.assertEqual(tiny['net_cents'], 6)
        self.assertEqual(tiny['vat_cents'], 1)
        with self.assertRaises(ValueError):
            calculate([{'quantity': '-1'}])

    def test_global_price_is_one_package_even_for_two_cables(self):
        value = example()
        value.update(pricing_mode='global', layout='chantier')
        value['items'] = [{'description': 'Réparation de 2 câbles endommagés', 'quantity': '1', 'unit_price': '500', 'vat': '20'}]
        document = self.invoice(value)
        self.assertEqual(document['data']['totals']['total_cents'], 60000)
        self.assertEqual(document['data']['items'][0]['unit'], 'forfait')
        self.assertEqual(self.store.new('invoice')['data']['pricing_mode'], 'global')
        value['items'][0]['quantity'] = '2'
        with self.assertRaisesRegex(ValueError, 'quantité de 1'):
            self.invoice(value)
        value['pricing_mode'] = 'detailed'
        self.assertEqual(self.invoice(value)['data']['totals']['total_cents'], 120000)
        issued = self.store.issue(document['id'], document['revision'])
        body = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(self.store.pdf(issued['id']))).pages)
        self.assertNotIn('Qté', body)
        self.assertNotIn('Prix unitaire', body)
        self.assertNotIn('1 forfait', body)
        self.assertIn('600,00', body)
        self.assertIn('Réparation de 2 câbles', body)

    def test_many_unpriced_works_share_one_amount_and_survive_reload(self):
        value = example()
        value.update(pricing_mode='global', work_entries=['Pose de projecteurs', 'Raccordement électrique', 'Vérification de l’installation'])
        value['items'] = [{'description': '', 'quantity': '1', 'unit_price': '3500', 'vat': '20'}]
        document = self.invoice(value)
        self.assertEqual(document['data']['work_entries'], value['work_entries'])
        self.assertEqual(len(document['data']['items']), 1)
        self.assertIn('Pose de projecteurs\n\nRaccordement', document['data']['items'][0]['description'])
        self.assertEqual(document['data']['totals']['total_cents'], 420000)
        for layout in ('modern', 'chantier'):
            updated = {**document['data'], 'layout': layout}
            document = self.store.save(document['id'], updated, document['revision'])
            text = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(self.store.pdf(document['id']))).pages)
            for work in value['work_entries']:
                self.assertIn(work, text)
            for forbidden in ('QTÉ', 'P.U. HT', 'Prix unitaire', '1 forfait', 'Qté :'):
                self.assertNotIn(forbidden, text)
        saved = self.store.get(document['id'])
        self.assertEqual(saved['data']['work_entries'], value['work_entries'])
        saved['data']['work_entries'].append('')
        document = self.store.save(saved['id'], saved['data'], saved['revision'])
        with self.assertRaisesRegex(ValueError, 'chaque travail'):
            self.store.issue(document['id'], document['revision'])

    def test_per_service_prices_export_in_both_layouts_and_remain_frozen(self):
        value = example()
        value.update(pricing_mode='detailed', items=[
            {'description':'Pose de projecteurs', 'quantity':'1', 'unit_price':'325.50', 'vat':'20'},
            {'description':'Raccordement électrique', 'quantity':'1', 'unit_price':'174.50', 'vat':'10'}])
        for layout in ('modern', 'chantier'):
            with self.subTest(layout=layout):
                doc = self.invoice({**value, 'layout':layout})
                doc = self.store.issue(doc['id'], doc['revision'])
                self.assertEqual(doc['data']['totals']['net_cents'], 50000)
                self.assertEqual(doc['data']['totals']['total_cents'], 58255)
                pdf = self.store.pdf(doc['id'])
                body = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
                for expected in ('325,50', '174,50', '582,55', 'TVA 20 %', 'TVA 10 %'):
                    self.assertIn(expected, body)
                for forbidden in ('QTÉ', 'P.U. HT', 'Prix unitaire', '1 forfait'):
                    self.assertNotIn(forbidden, body)
                self.assertEqual(self.store.get(doc['id'])['data']['pricing_mode'], 'detailed')
                credit = self.store.convert(doc['id'], credit=True)
                changed = {**credit['data'], 'pricing_mode':'global', 'work_entries':['Autres travaux'],
                           'items':[{'description':'Autres travaux', 'quantity':'1', 'unit_price':'1', 'vat':'20'}]}
                credit = self.store.save(credit['id'], changed, credit['revision'])
                self.assertEqual(credit['data']['pricing_mode'], 'detailed')
                self.assertEqual(credit['data']['items'], doc['data']['items'])
                self.assertEqual(credit['data']['work_entries'], doc['data']['work_entries'])
                self.assertEqual(self.store.pdf(doc['id']), pdf)

    def test_quote_conversion_and_project_keep_per_service_mode(self):
        value = {**example(), 'pricing_mode':'detailed'}
        client = self.store.save_client(CLIENT)
        value.update(client_id=client['id'], work_reference='PRIX-PAR-PRESTATION')
        project = self.store.save_project(value)
        self.assertEqual(project['pricing_mode'], 'detailed')
        doc = self.store.new('quote', value)
        doc = self.store.issue(doc['id'], doc['revision'])
        converted = self.store.convert(doc['id'])
        self.assertEqual(converted['data']['pricing_mode'], 'detailed')
        self.assertEqual(converted['data']['items'], doc['data']['items'])

    def test_projects_keep_multiple_contacts_and_isolate_document_snapshots(self):
        client = self.store.save_client({**CLIENT, 'contact': 'M. Ludovic Vujicic'})
        value = example()
        value.update(client_id=client['id'], work_reference='Z000000 Exempleville')
        value['client'] = {**client, 'contact': 'M. David Fernandes'}
        project = self.store.save_project(value)
        saved = self.store.status()['clients'][0]
        self.assertEqual(saved['contact'], 'M. Ludovic Vujicic')
        self.assertEqual(saved['contacts'], ['M. Ludovic Vujicic', 'M. David Fernandes'])
        self.assertNotIn('date', project)
        self.assertNotIn('advance_amount', project)
        self.assertNotIn('number', project)
        document = self.invoice(value)
        issued = self.store.issue(document['id'], document['revision'])
        frozen_pdf = self.store.pdf(issued['id'])
        value['client']['contact'] = 'Nouveau contact'
        value['items'][0]['unit_price'] = '5'
        same = self.store.save_project(value)
        self.assertEqual(same['id'], project['id'])
        self.assertEqual(len(self.store.status()['projects']), 1)
        self.assertEqual(self.store.get(issued['id'])['data']['client']['contact'], 'M. David Fernandes')
        self.assertEqual(self.store.pdf(issued['id']), frozen_pdf)
        self.store.save_client({**CLIENT, 'contact': 'Autre contact'}, client['id'])
        self.assertIn('M. David Fernandes', self.store.status()['clients'][0]['contacts'])
        other = self.store.save_client({**CLIENT, 'name': 'Autre entreprise'})
        with self.assertRaisesRegex(ValueError, 'autre client'):
            self.store.save_project({**value, 'client_id': other['id']}, project['id'])
        distinct = self.store.save_project({**value, 'client_id': other['id']})
        self.assertNotEqual(distinct['id'], project['id'])

    def test_project_templates_survive_backup_and_validate_required_fields(self):
        value = example()
        with self.assertRaisesRegex(ValueError, 'client enregistré'):
            self.store.save_project(value)
        client = self.store.save_client(CLIENT)
        value.update(client_id=client['id'], work_reference='CHANTIER-BACKUP')
        value['client']['contact'] = 'Contact chantier'
        project = self.store.save_project(value)
        location = Path(self.temp.name) / 'restored'
        location.mkdir()
        (location / 'facto.sqlite3').write_bytes(self.store.backup())
        restored = Store(location).status()
        self.assertEqual(restored['projects'][0]['id'], project['id'])
        self.assertIn('Contact chantier', restored['clients'][0]['contacts'])
        value['items'][0]['description'] = ''
        with self.assertRaisesRegex(ValueError, 'Décris'):
            self.store.save_project(value)

    def test_issue_immutable_pdf_and_identity(self):
        draft = self.invoice()
        issued = self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(issued['number'], 'FAC-' + today()[:4] + '-00001')
        before = self.store.pdf(issued['id'])
        self.assertTrue(before.startswith(b'%PDF'))
        updated = {**COMPANY, 'address': 'Nouvelle adresse', 'iban': 'FR76 0000 0000'}
        self.store.save_company(updated)
        self.assertEqual(before, self.store.pdf(issued['id']))
        self.assertEqual(self.store.get(issued['id'])['company']['address'], COMPANY['address'])
        with self.assertRaisesRegex(ValueError, 'ne peut plus'):
            self.store.save(issued['id'], example(), issued['revision'])
        with self.assertRaisesRegex(ValueError, 'SIREN'):
            self.store.save_company({**updated, 'siren': '000000000'})
        with self.assertRaises(ValueError):
            self.store.delete_draft(issued['id'])
        self.assertEqual(self.store.issue(issued['id'], draft['revision'])['number'], issued['number'])

    def test_validation_failure_does_not_consume_number(self):
        value = example()
        value['client']['name'] = ''
        draft = self.invoice(value)
        with self.assertRaisesRegex(ValueError, 'Nom du client'):
            self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(self.store.numbering()['invoice_next'], 1)
        saved = self.store.save(draft['id'], example(), draft['revision'])
        self.assertTrue(self.store.issue(saved['id'], saved['revision'])['number'].endswith('00001'))

    def test_issue_without_client_identifiers_or_removed_dates(self):
        value = example()
        value['client'].update(siren='', vat_number='', postcode='')
        value.pop('due_date')
        value.pop('service_date')
        draft = self.invoice(value)
        issued = self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(issued['state'], 'issued')
        self.assertEqual(issued['data']['due_date'], '')
        self.assertEqual(issued['data']['service_date'], '')
        self.assertEqual(issued['data']['client']['postcode'], '')
        with patch('core.today', return_value=(date.fromisoformat(today()) + timedelta(days=90)).isoformat()):
            self.assertEqual(self.store.get(issued['id'])['status'], 'À régler')
        content = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(self.store.pdf(issued['id']))).pages)
        self.assertNotIn('Livraison / réalisation', content)
        self.assertNotIn('Échéance', content)

    def test_old_draft_dates_are_cleared_at_issue_and_quote_validity_remains(self):
        draft = self.invoice()
        legacy = copy.deepcopy(draft['data'])
        legacy.update(service_date='2025-01-01', due_date='2025-02-01')
        with self.store.db() as db:
            db.execute('UPDATE documents SET data=? WHERE id=?', (json.dumps(legacy), draft['id']))
        issued = self.store.issue(draft['id'], draft['revision'])
        with self.store.db() as db:
            stored = json.loads(db.execute('SELECT data FROM documents WHERE id=?', (draft['id'],)).fetchone()[0])
        self.assertEqual(stored['due_date'], '')
        self.assertEqual(stored['service_date'], '')
        quote = example()
        quote['client'].update(siren='', vat_number='')
        quote['valid_until'] = ''
        draft_quote = self.store.new('quote', quote)
        with self.assertRaisesRegex(ValueError, 'validité du devis'):
            self.store.issue(draft_quote['id'], draft_quote['revision'])

    def test_pdf_generation_failure_rolls_back_number_and_state(self):
        draft = self.invoice()
        with patch('pdf_export.render_pdf', side_effect=RuntimeError('test failure')):
            with self.assertRaises(RuntimeError):
                self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(self.store.get(draft['id'])['state'], 'draft')
        self.assertEqual(self.store.numbering()['invoice_next'], 1)

    def test_concurrent_numbers_and_chronology(self):
        docs = [self.invoice() for _ in range(4)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            result = list(executor.map(lambda d: self.store.issue(d['id'], d['revision']), docs))
        self.assertEqual(sorted(int(d['number'].split('-')[-1]) for d in result), [1, 2, 3, 4])
        older = example()
        older['date'] = (date.fromisoformat(today()) - timedelta(days=1)).isoformat()
        draft = self.invoice(older)
        with self.assertRaisesRegex(ValueError, 'chronologique'):
            self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(self.store.numbering()['invoice_next'], 5)

    def test_quote_conversion_credit_shared_sequence(self):
        quote = self.store.new('quote', example())
        quote = self.store.issue(quote['id'], quote['revision'])
        self.assertTrue(quote['number'].startswith('DEV-'))
        invoice = self.store.convert(quote['id'])
        self.assertEqual(invoice['id'], self.store.convert(quote['id'])['id'])
        self.assertEqual(invoice['data']['reference'], quote['number'])
        invoice = self.store.issue(invoice['id'], invoice['revision'])
        credit = self.store.convert(invoice['id'], credit=True)
        modified = copy.deepcopy(credit['data'])
        modified['items'][0]['unit_price'] = '0'
        credit = self.store.save(credit['id'], modified, credit['revision'])
        self.assertEqual(credit['data']['totals']['total_cents'], invoice['data']['totals']['total_cents'])
        credit = self.store.issue(credit['id'], credit['revision'])
        self.assertTrue(credit['number'].endswith('00002'))
        self.assertEqual(self.store.get(invoice['id'])['status'], 'Avoir total')
        self.assertEqual(self.store.status()['stats']['due_cents'], 0)
        text = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(self.store.pdf(credit['id']))).pages)
        self.assertIn(invoice['number'], text)
        self.assertIn('-1 662,00', text)

    def test_payment_idempotency_and_no_overpayment(self):
        draft = self.invoice()
        issued = self.store.issue(draft['id'], draft['revision'])
        payment = {'amount': '62.00', 'date': today(), 'method': 'Virement', 'request_id': 'first'}
        first = self.store.add_payment(issued['id'], payment)
        self.assertEqual(first['paid_cents'], 6200)
        self.assertEqual(self.store.add_payment(issued['id'], payment)['paid_cents'], 6200)
        with self.assertRaises(ValueError):
            self.store.add_payment(issued['id'], {**payment, 'request_id': 'overpay', 'amount': '999999'})
        final = self.store.add_payment(issued['id'], {**payment, 'request_id': 'last', 'amount': '1600'})
        self.assertEqual(final['status'], 'Payée')
        self.assertEqual(final['remaining_cents'], 0)

    def test_revision_conflict_and_demo_never_issued(self):
        draft = self.invoice()
        changed = self.store.save(draft['id'], example(), draft['revision'])
        with self.assertRaisesRegex(ValueError, 'autre fenêtre'):
            self.store.save(draft['id'], example(), draft['revision'])
        demo = specimen(self.store)
        with self.assertRaisesRegex(ValueError, 'spécimen'):
            self.store.issue(demo['id'], demo['revision'])

    def test_start_number_config_and_lock(self):
        self.store.save_numbering({'invoice_prefix': 'F', 'invoice_start': 42, 'quote_prefix': 'D', 'quote_start': 8})
        draft = self.invoice()
        issued = self.store.issue(draft['id'], draft['revision'])
        self.assertTrue(issued['number'].endswith('00042'))
        with self.assertRaisesRegex(ValueError, 'figée'):
            self.store.save_numbering({'invoice_prefix': 'F', 'invoice_start': 43})

    def test_logo_normalization_and_pdf_embedding(self):
        from PIL import Image
        buffer = io.BytesIO()
        Image.new('RGB', (200, 60), (56, 91, 223)).save(buffer, format='PNG')
        logo = 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')
        company = self.store.save_company({**COMPANY, 'logo': logo})
        self.assertTrue(company['logo'].startswith('data:image/png;base64,'))
        draft = self.invoice()
        self.assertTrue(self.store.pdf(draft['id']).startswith(b'%PDF'))
        with self.assertRaisesRegex(ValueError, 'image lisible'):
            self.store.save_company({**COMPANY, 'logo': 'data:image/png;base64,AAAA'})

    def test_backup_restores_pdf_and_payment_data(self):
        draft = self.invoice()
        issued = self.store.issue(draft['id'], draft['revision'])
        self.store.add_payment(issued['id'], {'amount': '50', 'date': today(), 'request_id': 'test'})
        restored = sqlite3.connect(':memory:')
        restored.deserialize(self.store.backup())
        self.assertEqual(restored.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        self.assertEqual(restored.execute('SELECT amount FROM payments').fetchone()[0], 5000)
        pdf = restored.execute('SELECT pdf FROM documents WHERE id=?', (issued['id'],)).fetchone()[0]
        self.assertEqual(hashlib.sha256(pdf).digest(), hashlib.sha256(self.store.pdf(issued['id'])).digest())
        restored.close()

    def test_advance_is_recorded_once_and_requires_reference(self):
        value = example()
        value.update(advance_amount='200', advance_reference='Acompte AC-001 déjà encaissé', layout='chantier', work_reference='CHANTIER-42')
        draft = self.invoice(value)
        issued = self.store.issue(draft['id'], draft['revision'])
        self.assertEqual(issued['paid_cents'], 20000)
        self.assertEqual(issued['remaining_cents'], 146200)
        paid = self.store.add_payment(issued['id'], {'amount': '1462', 'date': today(), 'request_id': 'balance'})
        self.assertEqual(paid['status'], 'Payée')
        text = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(self.store.pdf(issued['id']))).pages)
        self.assertIn('CHANTIER-42', text)
        self.assertIn('1 462,00', text)
        self.assertIn('ACOMPTE REÇU', text)
        missing = self.invoice({**example(), 'advance_amount': '1'})
        with self.assertRaisesRegex(ValueError, 'Référence'):
            self.store.issue(missing['id'], missing['revision'])
        with self.assertRaises(ValueError):
            self.invoice({**example(), 'advance_amount': '99999'})
        credit = self.store.convert(issued['id'], credit=True)
        self.assertEqual(credit['data']['advance_cents'], 0)

    def test_chantier_template_contact_bank_and_multipage(self):
        self.store.save_company({**COMPANY, 'pdf_template': 'chantier', 'bank_name': 'Banque de démonstration',
                                 'vat_note': 'TVA exigible sur les encaissements.', 'trade_label': 'Artisan de démonstration'})
        self.assertEqual(self.store.new('invoice')['data']['layout'], 'chantier')
        value = example()
        value.update(layout='chantier', work_reference='CHANTIER-PONT')
        value['client']['contact'] = 'M. Contact test'
        draft = self.invoice(value)
        pdf = self.store.pdf(draft['id'])
        reader = PdfReader(io.BytesIO(pdf))
        text = '\n'.join(page.extract_text() for page in reader.pages)
        for expected in ['M. Contact test', 'Banque de démonstration', 'CHANTIER-PONT', 'SOLDE À PAYER', 'encaissements']:
            self.assertIn(expected, text)
        long = copy.deepcopy(value)
        long['items'] *= 15
        document = self.invoice(long)
        issued = self.store.issue(document['id'], document['revision'])
        pages = PdfReader(io.BytesIO(self.store.pdf(issued['id']))).pages
        self.assertGreater(len(pages), 1)
        for index, page in enumerate(pages, 1):
            self.assertIn(issued['number'], page.extract_text())
            self.assertIn(f'Page {index} / {len(pages)}', page.extract_text())

    def test_custom_footer_replaces_automatic_wording_and_issued_pdf_is_frozen(self):
        vat='N° TVA INTRACOMMUNAUTAIRE FR 32 123 456 789 - TVA EXIGIBLE SUR LES\nENCAISSEMENTS'
        payment='En cas de retard de paiement, seront exigibles, conformément à l’article L 441-6 du code de commerce, une indemnité calculée sur la base de trois le taux de l’intérêt légal en vigueur ainsi qu’une indemnité forfaitaire pour frais de recouvrement de 40 euros. Net sans escompte.'
        self.store.save_company({**COMPANY,'document_vat_footer':vat,'document_payment_footer':payment})
        for layout in ('chantier','modern'):
            for kind in ('invoice','quote'):
                with self.subTest(layout=layout,kind=kind):
                    doc=self.store.new(kind,{**example(),'layout':layout})
                    content=' '.join(page.extract_text() for page in PdfReader(io.BytesIO(self.store.pdf(doc['id']))).pages)
                    content=' '.join(content.split())
                    self.assertIn(' '.join(vat.split()),content)
                    self.assertIn(payment,content)
                    self.assertEqual(content.count('40 euros'),1)
                    self.assertNotIn('sans rappel',content)
                    self.assertNotIn('Escompte pour paiement anticipé',content)
                    self.assertNotIn('Pénalités de retard :',content)
        doc=self.invoice({**example(),'layout':'chantier'})
        issued=self.store.issue(doc['id'],doc['revision'])
        original=self.store.pdf(issued['id'])
        self.assertEqual(issued['company']['document_payment_footer'],payment)
        self.store.save_company({**self.store.company(),'document_payment_footer':'Nouveau texte pour les prochains documents.'})
        self.assertEqual(self.store.pdf(issued['id']),original)

    def test_multipage_pdf_numbering_and_specimen(self):
        output = HERE / '.qa'
        output.mkdir(exist_ok=True)
        demo = specimen(self.store)
        pdf = self.store.pdf(demo['id'])
        (output / 'specimen-facture.pdf').write_bytes(pdf)
        reader = PdfReader(io.BytesIO(pdf))
        self.assertIn('SPÉCIMEN', ''.join(page.extract_text() for page in reader.pages))
        quote = specimen(self.store, 'quote')
        quote_pdf = self.store.pdf(quote['id'])
        (output / 'specimen-devis.pdf').write_bytes(quote_pdf)
        self.assertEqual(len(reader.pages), 1)
        self.assertEqual(len(PdfReader(io.BytesIO(quote_pdf)).pages), 1)
        long = example()
        long['items'] = [dict(long['items'][0], description=f'Ligne {i+1} - Prestation détaillée avec contrôle de la pagination et des montants.', unit_price='19.95') for i in range(65)]
        draft = self.invoice(long)
        issued = self.store.issue(draft['id'], draft['revision'])
        pdf = self.store.pdf(issued['id'])
        (output / 'facture-multipage-test.pdf').write_bytes(pdf)
        pages = PdfReader(io.BytesIO(pdf)).pages
        self.assertGreater(len(pages), 1)
        for index, page in enumerate(pages, 1):
            self.assertIn(issued['number'], page.extract_text())
            self.assertIn(f'Page {index} / {len(pages)}', page.extract_text())


if __name__ == '__main__':
    unittest.main(verbosity=2)
