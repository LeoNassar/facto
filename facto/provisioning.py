"""Optional private installer settings; generic Facto ships without a preset."""
import json
from pathlib import Path

from core import company_data

PRESET_NAME = 'company-preset.json'


def apply_company_preset(store, preset_path):
    path = Path(preset_path)
    if not path.is_file():
        return False
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM settings WHERE key='company'").fetchone():
            return False
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # A private preset only initializes a new, empty accounting space.
        for table in ('documents', 'clients', 'projects', 'ledger_history'):
            if table in tables and db.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone():
                return False
        try:
            if path.stat().st_size > 1_000_000:
                raise ValueError()
            preset = json.loads(path.read_text(encoding='utf-8-sig'))
            if preset.get('schema') != 1 or not isinstance(preset.get('company'), dict):
                raise ValueError()
            company = company_data(preset['company'])
            if not company['name'] or len(company['siren']) != 9 or not company['siren'].isdigit():
                raise ValueError()
        except (ValueError, TypeError, AttributeError) as error:
            raise ValueError('Les coordonnées préconfigurées de cet installeur sont illisibles. Vos données existantes sont conservées.') from error
        db.execute("INSERT INTO settings(key,value) VALUES ('company',?)", (json.dumps(company, ensure_ascii=False),))
        return True
