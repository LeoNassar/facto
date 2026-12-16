"""Active invoice numbers and a lossless migration of legacy global constraints."""
from __future__ import annotations

import re
import sqlite3


def migrate_number_uniqueness(store):
    # Rebuild the table rather than editing sqlite_schema. Foreign keys are
    # checked before commit, following SQLite's generalized ALTER TABLE steps.
    db = sqlite3.connect(store.path, timeout=30)
    try:
        db.execute('PRAGMA foreign_keys=OFF')
        db.execute('BEGIN IMMEDIATE')
        for table in ('documents', 'ledger_history'):
            row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            if not row:
                continue
            sql, changed = re.subn(r'(\bnumber\s+TEXT(?:\s+NOT\s+NULL)?(?:\s+COLLATE\s+NOCASE)?)\s+UNIQUE\b',
                                  r'\1', row[0], count=1, flags=re.I)
            if not changed:
                continue
            dependent = db.execute("SELECT sql FROM sqlite_master WHERE tbl_name=? AND type IN ('index','trigger') AND sql IS NOT NULL", (table,)).fetchall()
            temporary = '__number_migration_' + table
            create = re.sub(r'^CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["\[]?' + table + r'["\]]?',
                            'CREATE TABLE ' + temporary, sql, count=1, flags=re.I)
            if create == sql:
                raise ValueError('Migration de numérotation : schéma inattendu.')
            db.execute(create)
            db.execute(f'INSERT INTO {temporary} SELECT * FROM {table}')
            db.execute(f'DROP TABLE {table}')
            db.execute(f'ALTER TABLE {temporary} RENAME TO {table}')
            for statement, in dependent:
                db.execute(statement)
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Migration de numérotation : une liaison de document est invalide.')
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.execute('PRAGMA foreign_keys=ON')
        db.close()


def number_owners(db, number, *, include_deleted=False, include_archives=True):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    result = []
    for kind, table in [('document', 'documents'), ('history', 'ledger_history'), ('archive', 'archive_files')]:
        if table not in tables or (kind == 'archive' and not include_archives):
            continue
        extra = " AND demo=0" if kind == 'document' else " AND category='invoice'" if kind == 'archive' else ''
        query = (f"SELECT id,{'ledger_id' if kind == 'archive' else 'NULL'} ledger_id,"
                 f"EXISTS(SELECT 1 FROM trash_items WHERE kind=? AND entity_id={table}.id) deleted "
                 f"FROM {table} WHERE number=? COLLATE NOCASE" + extra)
        for row in db.execute(query, (kind, number)):
            owner = dict(row)
            owner['kind'] = kind
            if include_deleted or not owner['deleted']:
                result.append(owner)
    return result


def number_conflict(db, number, *, excluding=(), include_archives=True, history_id=''):
    excluded = set(excluding)
    for owner in number_owners(db, number, include_archives=include_archives):
        if (owner['kind'], owner['id']) in excluded:
            continue
        if history_id and ((owner['kind'] == 'history' and owner['id'] == history_id) or
                           (owner['kind'] == 'archive' and owner['ledger_id'] == history_id)):
            continue
        return owner
    return None
