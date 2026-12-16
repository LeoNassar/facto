from __future__ import annotations

import base64
import copy
import io
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo
from numbering import migrate_number_uniqueness, number_conflict, number_owners
from document_names import invoice_export_details, invoice_export_filename

CENT = Decimal('.01')
DEFAULT_COMPANY = {
    'name': '', 'legal_form': '', 'capital': '', 'address': '', 'postcode': '', 'city': '',
    'siren': '', 'siret': '', 'registration': '', 'vat_number': '', 'email': '', 'phone': '',
    'iban': '', 'bic': '', 'bank_name': '', 'trade_label': '', 'vat_note': '', 'pdf_template': 'modern',
    'logo': '', 'vat_debits': False, 'legal_notes': '', 'default_pricing_mode': 'global',
    'payment_terms': 'Paiement par virement bancaire.',
    'late_rate': 'Taux de refinancement de la BCE majoré de 10 points de pourcentage',
    'discount_terms': 'Escompte pour paiement anticipé : néant.', 'default_vat': '20',
    'document_vat_footer': '', 'document_payment_footer': '',
}
COMPANY_FORMS = {'SAS', 'SASU', 'SARL', 'EURL', 'SA', 'SNC', 'SCI'}


def today() -> str:
    return datetime.now(ZoneInfo('Europe/Paris')).date().isoformat()


def now() -> str:
    return datetime.now(ZoneInfo('Europe/Paris')).isoformat()


def text(value, maximum=500) -> str:
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(value or '')).strip()[:maximum]


def decimal(value, label, maximum=Decimal('1000000000')) -> Decimal:
    cleaned = str(value or '0').replace(',', '.').replace(' ', '').replace('\u00a0', '')
    if not re.fullmatch(r'\d+(\.\d{1,6})?', cleaned):
        raise ValueError(f'{label} : saisis un nombre positif.')
    try:
        result = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f'{label} invalide.')
    if not result.is_finite() or result < 0 or result > maximum:
        raise ValueError(f'{label} hors limites.')
    return result


def cents(value) -> int:
    return int((decimal(value, 'Montant') * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def date_value(value, label, allow_empty=False):
    value = text(value, 10)
    if allow_empty and not value:
        return ''
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError(f'{label} : date invalide.')


def company_data(raw):
    result = {key: text(raw.get(key, default), 4000 if key in {'logo', 'legal_notes'} else 1200)
              for key, default in DEFAULT_COMPANY.items() if key not in {'logo', 'vat_debits'}}
    result['vat_debits'] = bool(raw.get('vat_debits'))
    result['siren'] = re.sub(r'\s+', '', result['siren'])
    result['siret'] = re.sub(r'\s+', '', result['siret'])
    result['vat_number'] = re.sub(r'\s+', '', result['vat_number']).upper()
    result['default_vat'] = str(decimal(raw.get('default_vat', '20'), 'TVA par défaut', Decimal('100')))
    result['pdf_template'] = 'chantier' if raw.get('pdf_template') == 'chantier' else 'modern'
    result['default_pricing_mode'] = 'global'
    result['logo'] = ''
    logo = str(raw.get('logo') or '')
    if logo:
        if not logo.startswith('data:image/') or len(logo) > 700_000:
            raise ValueError('Logo : choisis une image PNG ou JPEG de petite taille.')
        from PIL import Image
        try:
            image = Image.open(io.BytesIO(base64.b64decode(logo.split(',', 1)[1], validate=True)))
            if image.width * image.height > 16_000_000:
                raise ValueError('Logo trop grand.')
            image.thumbnail((800, 280))
            image = image.convert('RGBA')
            output = io.BytesIO()
            image.save(output, format='PNG', optimize=True)
            result['logo'] = 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
        except Exception:
            raise ValueError('Le logo n’est pas une image lisible.')
    return result


def client_data(raw):
    result = {key: text(raw.get(key), 1000 if key in {'address', 'delivery_address'} else 250)
              for key in ('name', 'contact', 'address', 'postcode', 'city', 'email', 'siren', 'vat_number', 'delivery_address')}
    result['type'] = 'person' if raw.get('type') == 'person' else 'business'
    result['vat_liable'] = bool(raw.get('vat_liable', True)) if result['type'] == 'business' else False
    result['siren'] = re.sub(r'\s+', '', result['siren'])
    result['vat_number'] = re.sub(r'\s+', '', result['vat_number']).upper()
    result['contacts'] = contact_names(raw.get('contacts', []), result['contact'])
    if result['type'] == 'person':
        result['siren'] = result['vat_number'] = ''
    return result


def contact_names(values, *extra):
    if not isinstance(values, list) or len(values) > 100:
        raise ValueError('Les contacts doivent être une liste de 100 noms maximum.')
    result, seen = [], set()
    for value in [*values, *extra]:
        value = text(value, 250)
        if value and value.casefold() not in seen:
            seen.add(value.casefold())
            result.append(value)
    return result[:100]


def calculate(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValueError('Ajoute entre 1 et 100 lignes de prestation ou de produit.')
    normalized, bases, total_discount = [], {}, 0
    for index, row in enumerate(items, 1):
        if not isinstance(row, dict):
            raise ValueError(f'Ligne {index} invalide.')
        quantity = decimal(row.get('quantity', '1'), f'Quantité ligne {index}', Decimal('1000000'))
        if quantity <= 0 or quantity.as_tuple().exponent < -3:
            raise ValueError(f'Ligne {index} : quantité positive, avec trois décimales maximum.')
        price = decimal(row.get('unit_price', '0'), f'Prix ligne {index}').quantize(CENT, rounding=ROUND_HALF_UP)
        rate = decimal(row.get('vat', '20'), f'TVA ligne {index}', Decimal('100')).quantize(CENT, rounding=ROUND_HALF_UP)
        discount = decimal(row.get('discount', '0'), f'Remise ligne {index}', Decimal('100')).quantize(CENT, rounding=ROUND_HALF_UP)
        gross = int((quantity * price * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        net = int((quantity * price * 100 * (1 - discount / 100)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        normalized.append({'description': text(row.get('description'), 12000), 'quantity': str(quantity),
                           'unit': text(row.get('unit', 'u.'), 30), 'unit_price': f'{price:.2f}',
                           'vat': f'{rate:.2f}', 'discount': f'{discount:.2f}', 'net_cents': net,
                           'discount_cents': gross - net})
        bases[rate] = bases.get(rate, 0) + net
        total_discount += gross - net
    breakdown = [{'rate': f'{rate:.2f}', 'base_cents': amount,
                  'vat_cents': int((Decimal(amount) * rate / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))}
                 for rate, amount in sorted(bases.items(), reverse=True)]
    net = sum(row['net_cents'] for row in normalized)
    vat = sum(row['vat_cents'] for row in breakdown)
    if net + vat > 100_000_000_000_000 or net + total_discount > 100_000_000_000_000:
        raise ValueError('Le montant du document dépasse la limite de calcul de cet outil.')
    return normalized, {'net_cents': net, 'vat_cents': vat, 'total_cents': net + vat,
                        'discount_cents': total_discount, 'breakdown': breakdown}


def document_data(raw, doc_type):
    items, totals = calculate(raw.get('items', []))
    inferred = 'global' if len(items) == 1 and items[0].get('unit') == 'forfait' and Decimal(items[0]['quantity']) == 1 else 'detailed'
    mode = 'global' if raw.get('pricing_mode', inferred) == 'global' else 'detailed'
    if mode == 'global':
        if len(items) != 1 or Decimal(items[0]['quantity']) != 1:
            raise ValueError('Le forfait global doit contenir une seule ligne avec une quantité de 1.')
        items[0]['unit'] = 'forfait'
    entries = raw.get('work_entries')
    if entries is None:
        entries = re.split(r'\n\s*\n', items[0]['description']) if mode == 'global' else [item['description'] for item in items]
    if not isinstance(entries, list) or not 1 <= len(entries) <= (50 if mode == 'global' else 100):
        raise ValueError('Ajoute entre 1 et 50 descriptions de travaux.')
    entries = [text(entry, 1200 if mode == 'global' else 12000) for entry in entries]
    if mode == 'global' and sum(len(entry) for entry in entries) > 12000:
        raise ValueError('Le descriptif des travaux doit rester inférieur à 12 000 caractères.')
    if mode == 'global':
        items[0]['description'] = '\n\n'.join(entry for entry in entries if entry)
    advance = cents(raw.get('advance_amount', '0')) if doc_type == 'invoice' else 0
    if advance > totals['total_cents']:
        raise ValueError('L’acompte déjà reçu ne peut pas dépasser le total TTC de la facture.')
    issued = date_value(raw.get('date', today()), 'Date du document')
    # Keep the historical keys for compatibility, without generating hidden dates.
    due = ''
    valid = date_value(raw.get('valid_until', ''), 'Fin de validité', allow_empty=True)
    service = ''
    manual_number = text(raw.get('manual_number'), 101) if doc_type == 'invoice' else ''
    if raw.get('numbering_mode') == 'manual' and manual_number and (len(manual_number) > 100 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._/-]*', manual_number)):
        raise ValueError('Le numéro de facture accepte 100 caractères maximum : lettres, chiffres, espaces, points, tirets et barres obliques.')
    return {'date': issued, 'due_date': due, 'valid_until': valid, 'service_date': service,
            'numbering_mode': 'manual' if doc_type == 'invoice' and raw.get('numbering_mode') == 'manual' else 'auto',
            'manual_number': manual_number,
            'title': text(raw.get('title'), 250), 'client_id': text(raw.get('client_id'), 50),
            'client': client_data(raw.get('client') or {}), 'items': items, 'totals': totals,
            'operation': raw.get('operation') if raw.get('operation') in {'goods', 'services', 'mixed'} else 'services',
            'order_number': text(raw.get('order_number'), 160), 'notes': text(raw.get('notes'), 5000),
            'zero_vat_reason': text(raw.get('zero_vat_reason'), 500),
            'consumer_warranty': text(raw.get('consumer_warranty'), 1000),
            'reference': text(raw.get('reference'), 160), 'work_reference': text(raw.get('work_reference'), 300),
            'layout': 'chantier' if raw.get('layout') == 'chantier' else 'modern',
            'advance_amount': f'{Decimal(advance)/100:.2f}', 'advance_cents': advance,
            'advance_reference': text(raw.get('advance_reference'), 250),
            'reference_sample': bool(raw.get('reference_sample')), 'pricing_mode': mode, 'work_entries': entries,
            'project_id': text(raw.get('project_id'), 50)}


def validate_issue(company, data, doc_type):
    errors = []
    if doc_type == 'invoice' and data.get('numbering_mode') == 'manual' and not data.get('manual_number'):
        errors.append('Numéro de facture choisi')
    for key, label in [('name', 'Raison sociale'), ('legal_form', 'Forme juridique'), ('address', 'Adresse de l’entreprise'),
                       ('postcode', 'Code postal de l’entreprise'), ('city', 'Ville de l’entreprise'), ('vat_number', 'Numéro de TVA de l’entreprise')]:
        if not company.get(key):
            errors.append(label)
    if not re.fullmatch(r'\d{9}', company.get('siren', '')):
        errors.append('SIREN de l’entreprise (9 chiffres)')
    if company.get('siret') and (not re.fullmatch(r'\d{14}', company['siret']) or not company['siret'].startswith(company.get('siren', ''))):
        errors.append('SIRET de l’entreprise cohérent avec son SIREN')
    if company.get('vat_number') and not re.fullmatch(r'FR[A-Z0-9]{2}\d{9}', company['vat_number']):
        errors.append('Numéro de TVA français de l’entreprise')
    if company.get('legal_form', '').upper() in COMPANY_FORMS and not company.get('capital'):
        errors.append('Capital social de l’entreprise')
    client = data['client']
    for key, label in [('name', 'Nom du client'), ('address', 'Adresse du client'), ('city', 'Ville du client')]:
        if not client.get(key):
            errors.append(label)
    if client['type'] == 'business':
        if client.get('siren') and not re.fullmatch(r'\d{9}', client['siren']):
            errors.append('SIREN du client (9 chiffres)')
    if any(not row['description'] for row in data['items']):
        errors.append('Description de chaque ligne')
    elif data.get('pricing_mode') == 'global' and any(not entry for entry in data.get('work_entries', [])):
        errors.append('Description de chaque travail')
    if any(Decimal(row['vat']) == 0 for row in data['items']) and not data['zero_vat_reason']:
        errors.append('Justification de la TVA à 0 %')
    if data.get('advance_cents', 0) and not data.get('advance_reference'):
        errors.append('Référence de la facture d’acompte ou du règlement déjà reçu')
    if data['date'] > today():
        errors.append('Date d’émission qui ne soit pas dans le futur')
    if doc_type in {'invoice', 'credit'}:
        if doc_type == 'invoice' and client['type'] == 'business' and (not company.get('late_rate') or not company.get('discount_terms')):
            errors.append('Pénalités de retard et conditions d’escompte')
    if doc_type == 'quote' and (not data['valid_until'] or data['valid_until'] < data['date']):
        errors.append('Date de validité du devis')
    if client['type'] == 'person' and data['operation'] in {'goods', 'mixed'} and not data['consumer_warranty']:
        errors.append('Garantie légale applicable aux biens vendus au particulier')
    if errors:
        raise ValueError('À compléter avant validation : ' + ' ; '.join(errors) + '.')


class Store:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / 'facto.sqlite3'
        with self.db() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY, data TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, client_id TEXT NOT NULL REFERENCES clients(id),
                    data TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS documents(
                    id TEXT PRIMARY KEY, type TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft', number TEXT,
                    data TEXT NOT NULL, company TEXT, revision INTEGER NOT NULL DEFAULT 1, created TEXT, updated TEXT,
                    source_id TEXT, demo INTEGER NOT NULL DEFAULT 0, pdf BLOB
                );
                CREATE TABLE IF NOT EXISTS sequences(series TEXT PRIMARY KEY,next_number INTEGER NOT NULL,last_date TEXT);
                CREATE TABLE IF NOT EXISTS payments(id TEXT PRIMARY KEY,document_id TEXT NOT NULL REFERENCES documents(id),
                    amount INTEGER NOT NULL,date TEXT NOT NULL,method TEXT,reference TEXT,created TEXT);
                CREATE INDEX IF NOT EXISTS document_source ON documents(source_id,type,state);
                CREATE TABLE IF NOT EXISTS trash_items(kind TEXT NOT NULL,entity_id TEXT NOT NULL,
                    batch_id TEXT NOT NULL,label TEXT NOT NULL,deleted_at TEXT NOT NULL,PRIMARY KEY(kind,entity_id));
            ''')
        migrate_number_uniqueness(self)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def company(self, db=None):
        if db is None:
            with self.db() as connection:
                return self.company(connection)
        row = db.execute("SELECT value FROM settings WHERE key='company'").fetchone()
        return {**DEFAULT_COMPANY, **(json.loads(row['value']) if row else {})}

    def save_company(self, raw):
        value = company_data(raw)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old = self.company(db)
            issued = db.execute("SELECT 1 FROM documents WHERE state!='draft' AND demo=0 LIMIT 1").fetchone()
            if issued and old['siren'] != value['siren']:
                raise ValueError('Cet espace contient déjà des documents émis pour ce SIREN. Utilise un autre espace de données pour une autre entreprise.')
            db.execute("INSERT INTO settings VALUES ('company',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(value),))
        return value

    def numbering(self, db=None):
        if db is None:
            with self.db() as connection:
                return self.numbering(connection)
        row = db.execute("SELECT value FROM settings WHERE key='numbering'").fetchone()
        value = {'invoice_format': 'date', 'invoice_prefix': 'FAC', 'quote_prefix': 'DEV', 'invoice_start': 1, 'quote_start': 1}
        if row:
            value.update(json.loads(row['value']))
        for name, series in [('invoice', 'FAC_DATE' if value['invoice_format'] == 'date' else 'FAC'), ('quote', 'DEV'), ('credit', 'FAC')]:
            sequence = db.execute('SELECT next_number FROM sequences WHERE series=?', (series,)).fetchone()
            value[name + '_locked'] = bool(sequence)
            value[name + '_next'] = sequence['next_number'] if sequence else value[('invoice' if name == 'credit' else name) + '_start']
        return value

    def save_numbering(self, raw):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old = self.numbering(db)
            invoice_format = raw.get('invoice_format', old['invoice_format'])
            if invoice_format not in {'date', 'sequence'}:
                raise ValueError('Format de numérotation inconnu.')
            if invoice_format != 'date' and db.execute("SELECT 1 FROM sequences WHERE series='FAC_DATE'").fetchone():
                raise ValueError('La numérotation par date déjà utilisée est figée.')
            value = {'invoice_format': invoice_format}
            for name in ('invoice', 'quote'):
                prefix = text(raw.get(name + '_prefix', old[name + '_prefix']), 12).upper()
                if not re.fullmatch(r'[A-Z0-9]{1,12}', prefix):
                    raise ValueError('Le préfixe doit contenir entre 1 et 12 lettres ou chiffres.')
                start = int(raw.get(name + '_start', old[name + '_start']))
                if not 1 <= start <= 99999999:
                    raise ValueError('Le numéro de départ doit être compris entre 1 et 99 999 999.')
                locked = old['credit_locked'] if name == 'invoice' else old[name + '_locked']
                if locked and (prefix != old[name + '_prefix'] or start != old[name + '_start']):
                    raise ValueError('La numérotation d’une série déjà utilisée est figée pour préserver sa continuité.')
                value[name + '_prefix'], value[name + '_start'] = prefix, start
            if value['invoice_prefix'] == value['quote_prefix']:
                raise ValueError('Choisis des préfixes différents pour les factures et les devis.')
            db.execute("INSERT INTO settings VALUES ('numbering',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(value),))
            return self.numbering(db)

    def save_client(self, raw, client_id=''):
        value = client_data(raw)
        if not value['name']:
            raise ValueError('Renseigne le nom du client.')
        client_id = client_id or uuid.uuid4().hex
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM trash_items WHERE kind='client' AND entity_id=?", (client_id,)).fetchone():
                raise ValueError('Ce client est dans la corbeille. Restaure-le avant de le modifier.')
            old = db.execute('SELECT data FROM clients WHERE id=?', (client_id,)).fetchone()
            if old:
                old = json.loads(old['data'])
                value['contacts'] = contact_names(old.get('contacts', []), old.get('contact'), *value['contacts'])
            db.execute('INSERT INTO clients VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated=excluded.updated',
                       (client_id, json.dumps(value), now()))
        return {'id': client_id, **value}

    def save_project(self, raw, project_id=''):
        client_id = text(raw.get('client_id'), 50)
        reference = text(raw.get('work_reference'), 300)
        if not client_id or not reference:
            raise ValueError('Choisis un client enregistré et renseigne la référence du chantier.')
        data = document_data(raw, 'invoice')
        if any(not item['description'] for item in data['items']):
            raise ValueError('Décris les travaux avant de mémoriser ce chantier.')
        value = {key: data[key] for key in ('work_reference', 'title', 'items', 'work_entries', 'operation', 'pricing_mode', 'zero_vat_reason', 'consumer_warranty')}
        value['contact'] = text(raw.get('contact', data['client'].get('contact')), 250)
        project_id = text(project_id, 50)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT data FROM clients WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='client')", (client_id,)).fetchone()
            if not row:
                raise ValueError('Ce client n’existe plus. Enregistre-le avant de mémoriser le chantier.')
            old = db.execute('SELECT client_id FROM projects WHERE id=?', (project_id,)).fetchone() if project_id else None
            if project_id and not old:
                raise ValueError('Ce chantier n’existe plus.')
            if old and old['client_id'] != client_id:
                raise ValueError('Ce chantier appartient à un autre client. Enregistre un nouveau chantier.')
            if not project_id:
                # Saving the same reference again updates its template, without duplicating it.
                for project in db.execute('SELECT id,data FROM projects WHERE client_id=?', (client_id,)):
                    if json.loads(project['data']).get('work_reference', '').casefold() == reference.casefold():
                        project_id = project['id']
                        break
            project_id = project_id or uuid.uuid4().hex
            db.execute('INSERT INTO projects VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,updated=excluded.updated',
                       (project_id, client_id, json.dumps(value), now()))
            client = client_data(json.loads(row['data']))
            client['contacts'] = contact_names(client['contacts'], value['contact'])
            db.execute('UPDATE clients SET data=?,updated=? WHERE id=?', (json.dumps(client), now(), client_id))
        return {'id': project_id, 'client_id': client_id, **value}

    def _read(self, db, document_id):
        row = db.execute("SELECT * FROM documents WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document')", (document_id,)).fetchone()
        if not row:
            raise ValueError('Ce document n’existe plus.')
        result = dict(row)
        result.pop('pdf', None)
        result['data'] = json.loads(result['data'])
        if result['state'] == 'draft':
            result['data']['due_date'] = ''
            result['data']['service_date'] = ''
        result['company'] = json.loads(result['company']) if result['company'] else self.company(db)
        for key, default in {'work_reference': '', 'advance_amount': '0.00', 'advance_cents': 0,
                             'advance_reference': '', 'reference_sample': False,
                             'layout': result['company'].get('pdf_template', 'modern')}.items():
            result['data'].setdefault(key, default)
        result['data']['client'].setdefault('contact', '')
        result['data'].setdefault('project_id', '')
        result['data'].setdefault('numbering_mode', 'auto')
        result['data'].setdefault('manual_number', '')
        result['data'].setdefault('pricing_mode', 'global' if len(result['data']['items']) == 1 and result['data']['items'][0].get('unit') == 'forfait' and Decimal(result['data']['items'][0]['quantity']) == 1 else 'detailed')
        result['data'].setdefault('work_entries', re.split(r'\n\s*\n', result['data']['items'][0]['description']) if result['data']['pricing_mode'] == 'global' else [item['description'] for item in result['data']['items']])
        result['payments'] = [dict(r) for r in db.execute('SELECT * FROM payments WHERE document_id=? ORDER BY date,created', (document_id,))]
        result['paid_cents'] = result['data']['advance_cents'] + sum(p['amount'] for p in result['payments'])
        credit = db.execute("SELECT id,number FROM documents WHERE type='credit' AND source_id=? AND state='issued'", (document_id,)).fetchone()
        result['credit'] = dict(credit) if credit else None
        total = result['data']['totals']['total_cents']
        result['remaining_cents'] = 0 if credit else max(0, total - result['paid_cents'])
        if result['state'] == 'draft':
            result['status'] = 'Exemple' if result['demo'] else 'Brouillon'
        elif result['type'] == 'quote':
            result['status'] = {'accepted': 'Accepté', 'declined': 'Refusé'}.get(result['state'], 'Expiré' if result['data']['valid_until'] < today() else 'Émis')
        elif result['type'] == 'credit':
            result['status'] = 'Avoir émis'
        elif credit:
            result['status'] = 'Avoir total'
        elif result['paid_cents'] >= total:
            result['status'] = 'Payée'
        elif result['data']['due_date'] and result['data']['due_date'] < today():
            result['status'] = 'En retard'
        elif result['paid_cents']:
            result['status'] = 'Partiellement payée'
        else:
            result['status'] = 'À régler'
        result['download_name'] = (invoice_export_filename(result['data']) if result['type']=='invoice' else '') or (result['number'] or ('SPECIMEN' if result['demo'] else 'BROUILLON'))+'.pdf'
        return result

    def get(self, document_id):
        with self.db() as db:
            return self._read(db, document_id)

    def status(self):
        with self.db() as db:
            docs = [self._read(db, row['id']) for row in db.execute("SELECT id FROM documents WHERE id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document') ORDER BY created DESC")]
            clients = [{'id': row['id'], **client_data(json.loads(row['data']))} for row in db.execute("SELECT * FROM clients WHERE id NOT IN (SELECT entity_id FROM trash_items WHERE kind='client') ORDER BY updated DESC")]
            projects = [{'id': row['id'], 'client_id': row['client_id'], **json.loads(row['data'])} for row in db.execute("SELECT * FROM projects WHERE client_id NOT IN (SELECT entity_id FROM trash_items WHERE kind='client') ORDER BY updated DESC")]
            compact = []
            for doc in docs:
                compact.append({key: doc[key] for key in ('id', 'type', 'state', 'number', 'status', 'revision', 'created', 'updated', 'demo', 'paid_cents', 'remaining_cents', 'source_id')} | {
                    'date': doc['data']['date'], 'due_date': doc['data']['due_date'], 'client_name': doc['data']['client']['name'],
                    'title': doc['data']['title'], 'totals': doc['data']['totals'],
                    'work_reference': doc['data'].get('work_reference', ''), 'contact': doc['data']['client'].get('contact', ''),
                    'reference_sample': bool(doc['data'].get('reference_sample'))})
            due = sum(d['remaining_cents'] for d in docs if d['type'] == 'invoice' and d['state'] == 'issued' and not d['demo'])
            return {'company': self.company(db), 'numbering': self.numbering(db), 'clients': clients, 'projects': projects, 'documents': compact, 'today': today(),
                    'stats': {'due_cents': due, 'drafts': sum(d['state'] == 'draft' and not d['demo'] for d in docs),
                              'invoices': sum(d['type'] == 'invoice' and d['state'] == 'issued' for d in docs)}}

    def new(self, doc_type, data=None, source_id=None, demo=False, company=None):
        if doc_type not in {'invoice', 'quote', 'credit'}:
            raise ValueError('Type de document invalide.')
        when = today()
        default = {'date': when, 'due_date': '',
                   'valid_until': (date.fromisoformat(when) + timedelta(days=30)).isoformat(), 'service_date': '',
                   'items': [{'description': '', 'quantity': '1', 'unit': 'forfait', 'unit_price': '0', 'vat': self.company()['default_vat']}],
                   'pricing_mode': 'global', 'work_entries': [''],
                   'client': {}, 'layout': self.company().get('pdf_template', 'modern')}
        value = document_data(data or default, doc_type)
        document_id = uuid.uuid4().hex
        with self.db() as db:
            db.execute('INSERT INTO documents(id,type,data,company,created,updated,source_id,demo) VALUES (?,?,?,?,?,?,?,?)',
                       (document_id, doc_type, json.dumps(value), json.dumps(company) if company else None, now(), now(), source_id, int(demo)))
        return self.get(document_id)

    def save(self, document_id, raw, revision):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            document = self._read(db, document_id)
            if document['state'] != 'draft':
                raise ValueError('Ce document est émis et ne peut plus être modifié. Crée un avoir ou un nouveau brouillon.')
            if document['revision'] != int(revision):
                raise ValueError('Ce document a changé dans une autre fenêtre ou sur un autre PC. Rouvre-le pour éviter d’écraser les modifications.')
            value = document_data(raw, document['type'])
            if document['type'] == 'credit':
                original = self._read(db, document['source_id'])
                for key in ('items', 'totals', 'pricing_mode', 'work_entries', 'client', 'client_id', 'operation', 'zero_vat_reason', 'consumer_warranty'):
                    value[key] = copy.deepcopy(original['data'][key])
                value['reference'] = original['number']
            db.execute('UPDATE documents SET data=?,revision=revision+1,updated=? WHERE id=?', (json.dumps(value), now(), document_id))
            return self._read(db, document_id)

    def issue(self, document_id, revision, export_details=None):
        from pdf_export import render_pdf
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            document = self._read(db, document_id)
            if document['state'] != 'draft':
                return document  # Retrying the same click must not allocate a second number.
            if document['demo']:
                raise ValueError('Ce document est un spécimen fictif. Crée un document avec les coordonnées réelles de ton entreprise et de ton client.')
            if document['revision'] != int(revision):
                raise ValueError('Le brouillon a changé. Enregistre-le et réessaie.')
            company = self.company(db)
            validate_issue(company, document['data'], document['type'])
            if document['type']=='invoice' and export_details is not None:
                document['data']['invoice_export'] = invoice_export_details(export_details)
            if document['type'] == 'credit':
                other = db.execute("SELECT id FROM documents WHERE source_id=? AND type='credit' AND state='issued'", (document['source_id'],)).fetchone()
                if other:
                    raise ValueError('Un avoir total a déjà été émis pour cette facture.')
            if document['type'] == 'invoice' and document['source_id']:
                other = db.execute("SELECT id FROM documents WHERE source_id=? AND type='invoice' AND state='issued' AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document')", (document['source_id'],)).fetchone()
                if other:
                    raise ValueError('Ce devis a déjà donné lieu à une facture complète.')
            numbering = self.numbering(db)
            manual_number = document['type'] == 'invoice' and document['data'].get('numbering_mode') == 'manual'
            date_number = document['type'] == 'invoice' and not manual_number and numbering['invoice_format'] == 'date'
            series = 'FAC_MANUAL' if manual_number else 'FAC_DATE' if date_number else 'DEV' if document['type'] == 'quote' else 'FAC'
            previous = db.execute('SELECT * FROM sequences WHERE series=?', (series,)).fetchone()
            category = 'quote' if document['type'] == 'quote' else 'invoice'
            next_number = previous['next_number'] if previous else numbering[category + '_start']
            number = (document['data']['manual_number'] if manual_number else document['data']['date'].replace('-', '') if date_number else
                      f"{numbering[category + '_prefix']}-{document['data']['date'][:4]}-{next_number:05d}")
            reserved = number_conflict(db, number)
            while reserved and not date_number and not manual_number:
                next_number += 1
                number = f"{numbering[category + '_prefix']}-{document['data']['date'][:4]}-{next_number:05d}"
                reserved = number_conflict(db, number)
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if reserved:
                raise ValueError(f'Le numéro {number} est déjà utilisé par un document actif. Choisis un autre numéro ou place le document concerné dans la corbeille.')
            last_date = previous['last_date'] if previous else ''
            if date_number:
                latest = db.execute("SELECT MAX(json_extract(data,'$.date')) FROM documents WHERE type='invoice' AND state!='draft' AND demo=0 AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document')").fetchone()[0]
                last_date = latest or ''
                if 'ledger_history' in tables:
                    latest = db.execute("SELECT MAX(json_extract(data,'$.date')) FROM ledger_history WHERE id NOT IN (SELECT entity_id FROM trash_items WHERE kind='history')").fetchone()[0]
                    last_date = max(last_date, latest or '')
            reused = any(owner['deleted'] for owner in number_owners(db, number, include_deleted=True))
            if not manual_number and not reused and last_date and document['data']['date'] < last_date:
                raise ValueError('La date est antérieure au dernier document de cette série. La numérotation doit rester chronologique.')
            document.update(number=number, state='issued', company=company, demo=False)
            pdf = render_pdf(document)
            db.execute('INSERT INTO sequences VALUES (?,?,?) ON CONFLICT(series) DO UPDATE SET next_number=excluded.next_number,last_date=excluded.last_date',
                       (series, next_number + 1, document['data']['date']))
            db.execute("UPDATE documents SET number=?,state='issued',company=?,pdf=?,data=?,revision=revision+1,updated=? WHERE id=?",
                       (number, json.dumps(company), pdf, json.dumps(document['data']), now(), document_id))
            return self._read(db, document_id)

    def pdf(self, document_id):
        from pdf_export import render_pdf
        with self.db() as db:
            row = db.execute("SELECT pdf FROM documents WHERE id=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document')", (document_id,)).fetchone()
            if not row:
                raise ValueError('Document introuvable.')
            return bytes(row['pdf']) if row['pdf'] else render_pdf(self._read(db, document_id))

    def convert(self, document_id, credit=False):
        original = self.get(document_id)
        if original['demo']:
            raise ValueError('Les spécimens ne peuvent pas être convertis en documents réels.')
        target = 'credit' if credit else 'invoice'
        required = 'invoice' if credit else 'quote'
        if original['type'] != required or original['state'] == 'draft':
            raise ValueError('Valide d’abord le document d’origine.')
        with self.db() as db:
            existing = db.execute("SELECT id FROM documents WHERE source_id=? AND type=? AND id NOT IN (SELECT entity_id FROM trash_items WHERE kind='document') ORDER BY created LIMIT 1", (document_id, target)).fetchone()
            if existing:
                return self._read(db, existing['id'])
        value = copy.deepcopy(original['data'])
        value['date'] = today()
        value['due_date'] = ''
        value['service_date'] = ''
        value['reference'] = original['number']
        value['numbering_mode'], value['manual_number'] = 'auto', ''
        value['title'] = ('Avoir total sur ' if credit else 'Facturation du devis ') + original['number']
        return self.new(target, value, source_id=document_id)

    def add_payment(self, document_id, raw):
        amount = cents(raw.get('amount', '0'))
        when = date_value(raw.get('date'), 'Date du règlement')
        payment_id = text(raw.get('request_id'), 80) or uuid.uuid4().hex
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            document = self._read(db, document_id)
            existing = db.execute('SELECT document_id FROM payments WHERE id=?', (payment_id,)).fetchone()
            if existing:
                if existing['document_id'] != document_id:
                    raise ValueError('Identifiant de règlement déjà utilisé.')
                return document
            if document['type'] != 'invoice' or document['state'] != 'issued' or document['credit']:
                raise ValueError('Les règlements concernent uniquement les factures émises sans avoir total.')
            if amount <= 0 or amount > document['remaining_cents']:
                raise ValueError('Le règlement doit être positif et ne pas dépasser le reste à payer.')
            if when < document['data']['date'] or when > today():
                raise ValueError('La date du règlement doit être comprise entre l’émission et aujourd’hui.')
            db.execute('INSERT INTO payments VALUES (?,?,?,?,?,?,?)',
                       (payment_id, document_id, amount, when, text(raw.get('method', 'Virement'), 80), text(raw.get('reference'), 160), now()))
            return self._read(db, document_id)

    def quote_state(self, document_id, new_state):
        if new_state not in {'accepted', 'declined', 'issued'}:
            raise ValueError('Statut de devis invalide.')
        with self.db() as db:
            document = self._read(db, document_id)
            if document['type'] != 'quote' or document['state'] == 'draft':
                raise ValueError('Seul un devis déjà émis peut être marqué accepté ou refusé.')
            db.execute('UPDATE documents SET state=?,updated=? WHERE id=?', (new_state, now(), document_id))
            return self._read(db, document_id)

    def delete_draft(self, document_id):
        from trash import Trash
        with self.db() as db:
            row = db.execute('SELECT state FROM documents WHERE id=?', (document_id,)).fetchone()
            if not row or row['state'] != 'draft':
                raise ValueError('Seuls les brouillons sans numéro peuvent être supprimés.')
        trash = Trash(self)
        plan = trash.preview('document', document_id)
        trash.delete('document', document_id, plan['signature'])

    def backup(self):
        temporary = self.directory / ('backup-' + uuid.uuid4().hex + '.sqlite3')
        try:
            with self.db() as source:
                destination = sqlite3.connect(temporary)
                try:
                    source.backup(destination)
                    destination.execute('PRAGMA journal_mode=DELETE')
                finally:
                    destination.close()
            return temporary.read_bytes()
        finally:
            if temporary.resolve().parent == self.directory.resolve():
                temporary.unlink(missing_ok=True)


def specimen(store: Store, doc_type='invoice'):
    company = {**DEFAULT_COMPANY, 'name': 'ATELIER EXEMPLE', 'legal_form': 'SAS', 'capital': '5 000 €',
               'address': '12 rue de la Démonstration', 'postcode': '75011', 'city': 'Paris',
               'siren': '000000000', 'siret': '00000000000000', 'registration': 'RCS Paris 000 000 000',
               'vat_number': 'FR00000000000', 'email': 'bonjour@exemple.invalid', 'phone': '01 00 00 00 00'}
    client = {'name': 'STUDIO DÉMO - client fictif', 'type': 'business', 'address': '8 avenue des Exemples',
              'postcode': '69002', 'city': 'Lyon', 'siren': '000000000', 'vat_number': 'FR00000000000', 'vat_liable': True}
    when = today()
    value = {'date': when, 'service_date': '', 'due_date': '',
             'valid_until': (date.fromisoformat(when)+timedelta(days=30)).isoformat(), 'title': 'Création de contenus et identité visuelle',
             'client': client, 'items': [
                 {'description': 'Conception de l’identité visuelle\nDirection artistique et déclinaisons pour les réseaux sociaux.', 'quantity': '1', 'unit': 'forfait', 'unit_price': '850', 'vat': '20', 'discount': '0'},
                 {'description': 'Création de visuels\nLivraison des fichiers aux formats web et haute définition.', 'quantity': '6', 'unit': 'visuel', 'unit_price': '75', 'vat': '20', 'discount': '10'},
                 {'description': 'Accompagnement et prise en main', 'quantity': '2', 'unit': 'heure', 'unit_price': '65', 'vat': '20', 'discount': '0'}],
             'notes': 'Exemple fictif destiné à présenter l’outil. Aucun montant n’est dû.', 'operation': 'services'}
    return store.new(doc_type, value, demo=True, company=company)
