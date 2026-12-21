from pathlib import Path
from contextlib import contextmanager
import json
import sqlite3
from .utils import now, doi_key, title_key


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS studies (
              id TEXT PRIMARY KEY, hash TEXT UNIQUE NOT NULL, path TEXT NOT NULL,
              filename TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
              title TEXT DEFAULT '', doi TEXT DEFAULT '', year TEXT DEFAULT '',
              model TEXT DEFAULT '', config_version TEXT DEFAULT '',
              record TEXT, review TEXT DEFAULT 'pending', duplicate_of TEXT,
              error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL,
              attempts INTEGER DEFAULT 0, revision INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS events (
              seq INTEGER PRIMARY KEY, study_id TEXT, action TEXT, detail TEXT, at TEXT
            );
            CREATE TABLE IF NOT EXISTS checkpoints (
              study_id TEXT, version TEXT, stage TEXT, payload TEXT,
              PRIMARY KEY(study_id,version,stage)
            );
            CREATE TABLE IF NOT EXISTS corrections (
              seq INTEGER PRIMARY KEY, study_id TEXT, field_id TEXT, before_value TEXT,
              after_value TEXT, note TEXT, at TEXT
            );
            CREATE TABLE IF NOT EXISTS insertions (
              matrix_id TEXT, study_id TEXT, revision INTEGER, state TEXT,
              rows TEXT, at TEXT, PRIMARY KEY(matrix_id,study_id)
            );
            CREATE TABLE IF NOT EXISTS batches (
              id TEXT PRIMARY KEY, state TEXT, cancel INTEGER DEFAULT 0, created TEXT
            );
            CREATE TABLE IF NOT EXISTS batch_items (
              batch_id TEXT, study_id TEXT, position INTEGER, state TEXT DEFAULT 'pending',
              error TEXT, PRIMARY KEY(batch_id,study_id)
            );
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def get(self, study_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM studies WHERE id=?', (study_id,)).fetchone()
            return dict(row) if row else None

    def all(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM studies ORDER BY updated DESC')]

    def ingest(self, hash_, path, filename):
        study_id = 'ST-' + hash_[:20]
        with self.connect() as db:
            existing = db.execute('SELECT id FROM studies WHERE hash=?', (hash_,)).fetchone()
            if existing:
                db.execute('INSERT INTO events VALUES(NULL,?,?,?,?)', (existing['id'], 'duplicate_hash', filename, now()))
                return existing['id']
            db.execute('INSERT INTO studies(id,hash,path,filename,created,updated) VALUES(?,?,?,?,?,?)',
                       (study_id, hash_, str(path), filename, now(), now()))
        return study_id

    def set(self, study_id, **values):
        allowed = {'status','title','doi','year','model','config_version','record','review','duplicate_of','error','attempts','revision'}
        if not set(values) <= allowed:
            raise ValueError('Unknown persistence field.')
        values['updated'] = now()
        with self.connect() as db:
            db.execute('UPDATE studies SET ' + ','.join(f'{k}=?' for k in values) + ' WHERE id=?', (*values.values(), study_id))

    def event(self, study_id, action, detail=''):
        with self.connect() as db:
            db.execute('INSERT INTO events VALUES(NULL,?,?,?,?)', (study_id, action, detail, now()))

    def recent(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM events ORDER BY seq DESC LIMIT 30')]

    def duplicate(self, study_id, values):
        doi, title, year = doi_key(values.get('doi')), title_key(values.get('title')), values.get('year')
        for row in self.all():
            if row['id'] == study_id or row['duplicate_of'] or not row['record']:
                continue
            if doi and doi != 'not reported' and doi == doi_key(row['doi']):
                return row['id']
            if title and title != 'notreported' and year not in ('Not reported', None, '') and title == title_key(row['title']) and str(year) == str(row['year']):
                return row['id']
        return None

    def checkpoint(self, study_id, version, stage, payload=None):
        with self.connect() as db:
            if payload is not None:
                db.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?,?,?)', (study_id,version,stage,json.dumps(payload)))
                return payload
            row = db.execute('SELECT payload FROM checkpoints WHERE study_id=? AND version=? AND stage=?', (study_id,version,stage)).fetchone()
            return json.loads(row['payload']) if row else None

    def meta(self, key, value=None):
        with self.connect() as db:
            if value is not None:
                db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)', (key,json.dumps(value)))
                return value
            row = db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
            return json.loads(row['value']) if row else None

    def insertion(self, matrix_id, study_id, revision=None, state=None, rows=None):
        with self.connect() as db:
            if state:
                db.execute('INSERT OR REPLACE INTO insertions VALUES(?,?,?,?,?,?)',
                           (matrix_id,study_id,revision,state,json.dumps(rows or {}),now()))
            row = db.execute('SELECT * FROM insertions WHERE matrix_id=? AND study_id=?', (matrix_id,study_id)).fetchone()
            return dict(row) if row else None

    def correction(self, study_id, key, before, after, note):
        with self.connect() as db:
            db.execute('INSERT INTO corrections VALUES(NULL,?,?,?,?,?,?)', (study_id,key,before,after,note,now()))

    def rename_study(self, old_id, new_id):
        with self.connect() as db:
            if db.execute('SELECT 1 FROM studies WHERE id=?',(new_id,)).fetchone():
                raise ValueError('That workbook Study_ID already has processing history; open that study instead.')
            db.execute('UPDATE studies SET id=?,review=?,updated=? WHERE id=?',(new_id,'pending',now(),old_id))
            for table in ('events','checkpoints','corrections','insertions','batch_items'):
                db.execute(f'UPDATE {table} SET study_id=? WHERE study_id=?',(new_id,old_id))
            db.execute('UPDATE studies SET duplicate_of=? WHERE duplicate_of=?',(new_id,old_id))

    def create_batch(self, batch_id, study_ids):
        with self.connect() as db:
            db.execute('INSERT INTO batches VALUES(?,?,0,?)', (batch_id,'pending',now()))
            db.executemany('INSERT OR IGNORE INTO batch_items(batch_id,study_id,position) VALUES(?,?,?)',
                           [(batch_id,s,i) for i,s in enumerate(study_ids)])

    def batch_items(self, batch_id):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT b.*,s.filename,s.status,s.review,s.error as study_error FROM batch_items b JOIN studies s ON s.id=b.study_id WHERE batch_id=? ORDER BY position', (batch_id,))]

    def batches(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM batches ORDER BY created DESC')]

    def batch_set(self, batch_id, state=None, cancel=None, study_id=None, item_state=None, error=None):
        with self.connect() as db:
            if state:
                db.execute('UPDATE batches SET state=? WHERE id=?', (state,batch_id))
            if cancel is not None:
                db.execute('UPDATE batches SET cancel=? WHERE id=?', (int(cancel),batch_id))
            if study_id:
                db.execute('UPDATE batch_items SET state=?,error=? WHERE batch_id=? AND study_id=?', (item_state,error,batch_id,study_id))

    def cancelled(self, batch_id):
        with self.connect() as db:
            return bool(db.execute('SELECT cancel FROM batches WHERE id=?', (batch_id,)).fetchone()['cancel'])
