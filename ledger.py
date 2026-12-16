"""Payment tracking for issued invoices and the user's older invoice tables."""
from __future__ import annotations

import csv
import io
import json
import re
import uuid
import zipfile
from datetime import date
from xml.etree import ElementTree as ET

from core import cents, date_value, now, text, today
from numbering import migrate_number_uniqueness, number_conflict

NS = {'t': 'urn:oasis:names:tc:opendocument:xmlns:text:1.0',
      'a': 'urn:oasis:names:tc:opendocument:xmlns:table:1.0',
      'o': 'urn:oasis:names:tc:opendocument:xmlns:office:1.0'}


def order_reference(label):
    """Recognise explicit order codes, without guessing from chantier numbers."""
    matches = re.findall(r'\b(?:CF\s*\d{3}\s*[A-Z]?\s*\d{4,12}|338\s*C\s*S?\s*\d{4,12})\b', str(label).upper())
    return ' / '.join(dict.fromkeys(re.sub(r'\s+', '', value) for value in matches))[:160]


def normalize(raw):
    value = {key: text(raw.get(key), limit) for key, limit in
             [('number', 100), ('label', 1500), ('client_name', 250), ('notes', 2500), ('source', 250), ('order_number', 160)]}
    if not value['number'] or not value['label']:
        raise ValueError('Renseigne le numéro de facture et le chantier ou le client.')
    value['date'] = date_value(raw.get('date'), 'Date de facture')
    if value['date'] > today():
        raise ValueError('Une ancienne facture ne peut pas être datée dans le futur.')
    value['net_cents'], value['vat_cents'] = cents(raw.get('net')), cents(raw.get('vat'))
    value['total_cents'] = value['net_cents'] + value['vat_cents']
    if not value['total_cents']:
        raise ValueError('Le montant de la facture doit être positif.')
    value['needs_review'] = bool(raw.get('needs_review'))
    payments = raw.get('payments', [])
    if not isinstance(payments, list) or len(payments) > 200:
        raise ValueError('Liste de règlements invalide (200 maximum).')
    value['payments'] = []
    for payment in payments:
        when = date_value(payment.get('date'), 'Date du règlement')
        amount = cents(payment.get('amount'))
        if not amount or not value['date'] <= when <= today():
            raise ValueError('Chaque règlement doit être positif, daté entre la facture et aujourd’hui.')
        value['payments'].append({'id': text(payment.get('id'), 80) or uuid.uuid4().hex,
                                  'date': when, 'amount': amount,
                                  'method': text(payment.get('method', 'Virement'), 80),
                                  'reference': text(payment.get('reference'), 160)})
    if sum(p['amount'] for p in value['payments']) > value['total_cents']:
        raise ValueError('Le total des règlements dépasse le montant TTC de la facture.')
    value['payments'].sort(key=lambda p: (p['date'], p['id']))
    return value


def editable(row):
    return {**row, 'net': f"{row['net_cents'] / 100:.2f}", 'vat': f"{row['vat_cents'] / 100:.2f}",
            'payments': [{**p, 'amount': f"{p['amount'] / 100:.2f}"} for p in row['payments']]}


def work_presentation(row):
    """Present structured references without changing the saved invoice or contact."""
    reference = ' '.join(text(row.get('work_reference'), 300).split())
    if not reference:
        label = row.get('label') or row.get('client_name') or ''
        return {'work_location': '', 'work_number': '', 'contact_first_name': '',
                'work_display_lines': [label] if label else [], 'work_display_label': label}
    first, _, remaining = reference.partition(' ')
    if re.fullmatch(r'(?=.*\d)[A-Za-z0-9][A-Za-z0-9._/-]*', first):
        number, location = first, remaining
    else:
        number, location = '', reference
    names = text(row.get('contact'), 250).split()
    while names and re.fullmatch(r'(?:m|mr|monsieur|mme|madame|mlle|mademoiselle)\.?', names[0], re.I):
        names.pop(0)
    first_name = names[-1] if names else ''
    parts = [value for value in (location, number, first_name) if value]
    return {'work_location': location, 'work_number': number, 'contact_first_name': first_name,
            'work_display_lines': parts, 'work_display_label': ' / '.join(parts)}


def finish(row):
    row.update(work_presentation(row))
    row['paid_cents'] = sum(p['amount'] for p in row['payments'])
    row['remaining_cents'] = None if row.get('needs_review') else max(0, row['total_cents'] - row['paid_cents'])
    row['status'] = ('À vérifier' if row.get('needs_review') else 'Avoir total' if row.get('credit') else
                     'Payée' if row['paid_cents'] >= row['total_cents'] else
                     'Partiellement payée' if row['paid_cents'] else 'À régler')
    if row.get('credit'):
        row['remaining_cents'] = 0
    # Allocate each invoice's actual tax mix to its receipts, rounded once.
    # The unpaid part takes the remainder so HT + VAT always equals TTC.
    total = row['total_cents']
    paid_net = (2 * row['paid_cents'] * row['net_cents'] + total) // (2 * total) if total else 0
    row['paid_net_cents'] = paid_net
    row['paid_vat_cents'] = row['paid_cents'] - paid_net
    if row['remaining_cents'] is None:
        row['remaining_net_cents'] = row['remaining_vat_cents'] = None
    elif not row['remaining_cents']:
        row['remaining_net_cents'] = row['remaining_vat_cents'] = 0
    else:
        row['remaining_net_cents'] = row['net_cents'] - paid_net
        row['remaining_vat_cents'] = row['vat_cents'] - row['paid_vat_cents']
    return row


def filter_rows(rows, params):
    year, basis, status = params.get('year', ''), params.get('basis', 'invoice'), params.get('status', '')
    query = params.get('q', '').casefold().strip()
    result = []
    for row in rows:
        dates = [p['date'] for p in row['payments']] if basis == 'payment' else [row['date']]
        if year and not any(d.startswith(year + '-') for d in dates):
            continue
        if status == 'due' and not (row['remaining_cents'] or 0) > 0:
            continue
        if status == 'paid' and row['status'] != 'Payée':
            continue
        if status == 'partial' and row['status'] != 'Partiellement payée':
            continue
        if status == 'review' and not row.get('needs_review'):
            continue
        if status == 'order_missing' and row.get('order_number'):
            continue
        if query and query not in ' '.join(str(row.get(k, '')) for k in ('number', 'label', 'work_reference', 'contact', 'work_display_label', 'client_name', 'notes', 'order_number')).casefold():
            continue
        result.append(row)
    return result


def parse_odt(content, filename='Tableau ODT'):
    """Read only the six known columns. Ambiguous installments remain unconfirmed."""
    if len(content) > 800_000:
        raise ValueError('Choisis un tableau ODT de 800 Ko maximum.')
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            info = archive.getinfo('content.xml')
            if info.file_size > 5_000_000:
                raise ValueError('Le contenu du tableau est trop volumineux.')
            xml = archive.read(info)
        if b'<!DOCTYPE' in xml.upper() or b'<!ENTITY' in xml.upper():
            raise ValueError('Ce document contient une structure XML non prise en charge.')
        root = ET.fromstring(xml)
    except (zipfile.BadZipFile, KeyError, ET.ParseError):
        raise ValueError('Ce fichier ne contient pas un tableau ODT lisible.')
    rows, warnings, seen = [], [], set()
    for table in root.findall('.//a:table', NS):
        table_rows = table.findall('a:table-row', NS)
        if not table_rows:
            continue
        def cells_of(row):
            cells = []
            for cell in row:
                repeat = min(int(cell.get('{' + NS['a'] + '}number-columns-repeated', '1')), 20)
                label = '\n'.join(''.join(p.itertext()).strip() for p in cell.findall('.//t:p', NS)).strip()
                cells.extend([(cell, label)] * repeat)
            return cells
        first = cells_of(table_rows[0])
        header = ' '.join(label for _, label in first).casefold()
        if 'fac' not in header or 'tva' not in header or 'payer' not in header:
            continue
        for index, table_row in enumerate(table_rows[1:], 2):
            cells = cells_of(table_row)
            if len(cells) < 6:
                continue
            number = cells[0][1].strip()
            if not number:  # Blank rows and handwritten total rows have no invoice number.
                continue
            try:
                if number.casefold() in seen:
                    raise ValueError('Numéro présent plusieurs fois dans le tableau.')
                def amount(column):
                    cell, label = cells[column]
                    return cell.get('{' + NS['o'] + '}value') or label.replace('€', '').replace('\u202f', '').strip()
                def dates(column):
                    cell, label = cells[column]
                    iso = cell.get('{' + NS['o'] + '}date-value')
                    if iso:
                        return [date_value(iso[:10], 'Date')]
                    values = []
                    for d, m, y in re.findall(r'(\d{1,2})/(\d{1,2})/(\d{2,4})', label):
                        year = int(y) + (2000 if len(y) == 2 else 0)
                        values.append(date(year, int(m), int(d)).isoformat())
                    if label and not values:
                        raise ValueError('Date non reconnue : ' + label)
                    return values
                invoice_dates, payment_dates = dates(4), dates(5)
                if len(invoice_dates) != 1:
                    raise ValueError('La date de facture est manquante ou ambiguë.')
                raw = {'number': number, 'label': cells[1][1], 'date': invoice_dates[0],
                       'net': amount(2), 'vat': amount(3), 'source': text(filename, 250), 'payments': [],
                       'needs_review': len(payment_dates) > 1,
                       'notes': ('Dates indiquées dans le tableau : ' + cells[5][1] +
                                 '. Les montants des versements restent à renseigner.') if len(payment_dates) > 1 else ''}
                value = normalize(raw)
                if len(payment_dates) == 1:
                    raw['payments'] = [{'date': payment_dates[0], 'amount': f"{value['total_cents'] / 100:.2f}",
                                        'method': 'Non précisé', 'reference': 'Date reprise du tableau'}]
                    value = normalize(raw)
                rows.append(editable(value))
                seen.add(number.casefold())
            except ValueError as error:
                warnings.append(f'Ligne {index} ({number}) : {error}')
            if len(rows) > 2000:
                raise ValueError('Le tableau dépasse 2 000 factures.')
    if not rows:
        raise ValueError('Aucune facture reconnue. Colonnes attendues : N° fac, chantier, HT, TVA, Date, payer le.')
    return {'rows': rows, 'warnings': warnings, 'count': len(rows),
            'review_count': sum(r['needs_review'] for r in rows),
            'net_cents': sum(r['net_cents'] for r in rows), 'total_cents': sum(r['total_cents'] for r in rows)}


class Ledger:
    def __init__(self, store):
        self.store = store
        with store.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS ledger_history(
                id TEXT PRIMARY KEY, number TEXT NOT NULL COLLATE NOCASE,
                data TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, updated TEXT NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS ledger_orders(kind TEXT NOT NULL,entity_id TEXT NOT NULL,
                number TEXT NOT NULL,received_date TEXT NOT NULL,revision INTEGER NOT NULL,updated TEXT NOT NULL,
                PRIMARY KEY(kind,entity_id))''')
        migrate_number_uniqueness(store)

    def rows(self):
        rows = []
        with self.store.db() as db:
            linked, originals = {}, {}
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='archive_files'").fetchone():
                for item in db.execute("SELECT id,ledger_id,name,data FROM archive_files WHERE ledger_id!='' AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='archive') ORDER BY CASE WHEN lower(name) LIKE '%.pdf' THEN 0 ELSE 1 END"):
                    linked.setdefault(item['ledger_id'], item['id'])
                    originals.setdefault(item['ledger_id'], json.loads(item['data']).get('own', {}))
            for item in db.execute("SELECT id FROM documents WHERE type='invoice' AND state='issued' AND demo=0 AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document')"):
                doc = self.store._read(db, item['id'])
                data, totals = doc['data'], doc['data']['totals']
                payments = doc['payments'][:]
                if data.get('advance_cents'):
                    payments.append({'id': 'advance', 'date': '', 'amount': data['advance_cents'],
                                     'method': 'Acompte antérieur', 'reference': data.get('advance_reference', '')})
                rows.append(finish({'id': doc['id'], 'kind': 'document', 'number': doc['number'],
                                    'date': data['date'], 'label': ' · '.join(filter(None, [data['title'], data.get('work_reference'),
                                                               data['client'].get('contact'), data.get('order_number')])),
                                    'client_name': data['client']['name'], 'notes': '', 'source': 'Facto',
                                    'work_reference':data.get('work_reference',''), 'contact':data['client'].get('contact',''),
                                    'order_number':data.get('order_number',''),
                                    'net_cents': totals['net_cents'], 'vat_cents': totals['vat_cents'],
                                    'total_cents': totals['total_cents'], 'payments': payments,
                                    'needs_review': False, 'credit': doc['credit']}))
            for item in db.execute("SELECT * FROM ledger_history WHERE id NOT IN (SELECT entity_id FROM trash_items WHERE kind='history')"):
                own = originals.get(item['id'], {})
                rows.append(finish({'id': item['id'], 'kind': 'history', 'revision': item['revision'], 'archive_id': linked.get(item['id'], ''),
                                    'work_reference':own.get('work_reference',''), 'contact':own.get('contact',''),
                                    'order_number':own.get('order_number',''), **json.loads(item['data'])}))
            orders = {(r['kind'],r['entity_id']):dict(r) for r in db.execute('SELECT * FROM ledger_orders')}
            for row in rows:
                saved = orders.get((row['kind'], row['id']))
                row['order_number'] = saved['number'] if saved else row.get('order_number') or order_reference(row['label'])
                row['order_received_date'] = saved['received_date'] if saved else ''
                row['order_revision'] = saved['revision'] if saved else 0
                row['order_status'] = 'received' if row['order_number'] else 'unrecorded' if row['kind']=='history' else 'awaiting'
        return sorted(rows, key=lambda r: (r['date'], r['number']), reverse=True)

    def status(self):
        rows = self.rows()
        years = sorted({d[:4] for r in rows for d in [r['date'], *[p['date'] for p in r['payments']]] if d}, reverse=True)
        return {'rows': rows, 'years': years, 'today': today()}

    def save_order(self, kind, record_id, raw):
        if kind not in {'document','history'}:
            raise ValueError('Choisis une facture du suivi.')
        number = text(raw.get('number'),160)
        received = date_value(raw.get('received_date'), 'Date de réception du bon') if raw.get('received_date') else ''
        if received and not number:
            raise ValueError('Renseigne la référence du bon de commande ou efface sa date de réception.')
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if kind=='document':
                document = self.store._read(db,record_id)
                if document['type']!='invoice' or document['state']!='issued' or document['demo']:
                    raise ValueError('Le bon concerne une facture émise.')
                issued = document['data']['date']
            else:
                item = db.execute("SELECT data FROM ledger_history WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='history')",(record_id,)).fetchone()
                if not item:
                    raise ValueError('Cette facture n’existe plus dans le suivi.')
                issued = json.loads(item['data'])['date']
            if received and not issued <= received <= today():
                raise ValueError('La réception du bon doit être datée entre la facture et aujourd’hui.')
            old = db.execute('SELECT revision FROM ledger_orders WHERE kind=? AND entity_id=?',(kind,record_id)).fetchone()
            revision = old['revision'] if old else 0
            if raw.get('revision') != revision:
                raise ValueError('Le bon de commande a changé dans une autre fenêtre ou sur un autre PC. Rouvre-le avant de modifier.')
            db.execute('INSERT INTO ledger_orders VALUES (?,?,?,?,?,?) ON CONFLICT(kind,entity_id) DO UPDATE SET number=excluded.number,received_date=excluded.received_date,revision=excluded.revision,updated=excluded.updated',
                       (kind,record_id,number,received,revision+1,now()))
        return {'number':number,'received_date':received,'revision':revision+1}

    def _unique(self, db, number, record_id=''):
        if number_conflict(db, number, excluding={('history', record_id)}, include_archives=False):
            raise ValueError('Ce numéro de facture est déjà présent dans Facto.')

    def save(self, raw, record_id='', revision=None):
        value = normalize(raw)
        record_id = text(record_id, 80)
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            self._unique(db, value['number'], record_id)
            if record_id:
                old = db.execute("SELECT * FROM ledger_history WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='history')", (record_id,)).fetchone()
                if not old or old['revision'] != revision:
                    raise ValueError('Cette ligne a changé. Rouvre-la avant de modifier.')
                revision += 1
                # Keep the provenance when editing the historical entry.
                value['source'] = json.loads(old['data']).get('source', '')
                db.execute('UPDATE ledger_history SET number=?,data=?,revision=?,updated=? WHERE id=?',
                           (value['number'], json.dumps(value), revision, now(), record_id))
            else:
                record_id, revision = uuid.uuid4().hex, 1
                db.execute('INSERT INTO ledger_history VALUES (?,?,?,?,?)',
                           (record_id, value['number'], json.dumps(value), revision, now()))
        return finish({'id': record_id, 'revision': revision, 'kind': 'history', **value})

    def import_rows(self, rows):
        if not isinstance(rows, list) or not 1 <= len(rows) <= 2000:
            raise ValueError('Import invalide (1 à 2 000 lignes).')
        values = [normalize(raw) for raw in rows]
        imported, skipped = 0, 0
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for value in values:
                try:
                    self._unique(db, value['number'])
                except ValueError:
                    skipped += 1
                    continue
                db.execute('INSERT INTO ledger_history VALUES (?,?,?,?,?)',
                           (uuid.uuid4().hex, value['number'], json.dumps(value), 1, now()))
                imported += 1
        return {'imported': imported, 'skipped': skipped}

    def add_payment(self, record_id, raw):
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            item = db.execute("SELECT * FROM ledger_history WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='history')", (record_id,)).fetchone()
            if not item:
                raise ValueError('Cette ancienne facture n’existe plus.')
            value = json.loads(item['data'])
            request_id = text(raw.get('request_id'), 80) or uuid.uuid4().hex
            if any(p['id'] == request_id for p in value['payments']):
                return {'id': record_id}
            if value['needs_review']:
                raise ValueError('Vérifie d’abord les anciens versements dans Modifier la ligne.')
            form = editable(value)
            form['payments'].append({**raw, 'id': request_id})
            value = normalize(form)
            db.execute('UPDATE ledger_history SET data=?,revision=revision+1,updated=? WHERE id=?',
                       (json.dumps(value), now(), record_id))
        return {'id': record_id}

    def delete(self, record_id, revision):
        from trash import Trash
        with self.store.db() as db:
            item = db.execute('SELECT revision FROM ledger_history WHERE id=?',(record_id,)).fetchone()
            if not item or item['revision']!=revision:
                raise ValueError('Cette ligne a changé. Rouvre-la avant de supprimer.')
        trash = Trash(self.store)
        plan = trash.preview('history',record_id)
        return trash.delete('history',record_id,plan['signature'])

    def csv(self, params):
        output = io.StringIO(newline='')
        writer = csv.writer(output, delimiter=';')
        writer.writerow(['N° facture', 'Chantier / chef de chantier', 'Bon de commande', 'HT', 'TVA',
                         'Date facture', 'Payé le', 'Réception du bon', 'Client', 'TTC', 'Réglé TTC', 'Reste TTC', 'Statut', 'Versements TTC', 'Notes'])
        def safe(value):
            value = str(value or '')
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else value
        cash = lambda value: '' if value is None else f'{value / 100:.2f}'.replace('.', ',')
        for r in filter_rows(self.rows(), params):
            writer.writerow([safe(r['number']), safe(r['work_display_label']), safe(r['order_number']), cash(r['net_cents']),
                             cash(r['vat_cents']), r['date'],
                             ' | '.join(p['date'] or 'Acompte antérieur' for p in r['payments']), r['order_received_date'],safe(r['client_name']),cash(r['total_cents']), cash(r['paid_cents']),
                             cash(r['remaining_cents']), r['status'],
                             ' | '.join((p['date'] or 'Acompte') + ' : ' + cash(p['amount']) for p in r['payments']), safe(r['notes'])])
        return ('\ufeff' + output.getvalue()).encode('utf-8')
