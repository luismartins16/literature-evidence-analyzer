from pathlib import Path
import json
import logging
import threading
import uuid
import re
from functools import wraps
from filelock import FileLock, Timeout
from config.settings import Settings
from config.taxonomy import load_methodology
from config.fields import CATALOG
from .database import Database
from .ingestion import store_upload
from .pdf_processing import read_pdf, chunks, Document
from .prompts import SYSTEM
from .providers import provider_for
from .schemas import Extraction, Record, Status
from .validation import merge
from .excel import Matrix, fields_for
from .utils import digest, atomic_json, safe_error

BIB = {'title','authors','year','venue','doi'}
CLASSIFY = {'validation_level','explainability_level','clinical_translation_level','clinical_relevance',
            'deployment_readiness','multifactoriality_level','eligibility','research_questions'}


def study_guard(method):
    @wraps(method)
    def guarded(self,study_id,*args,**kwargs):
        lock = self.study_locks.setdefault(study_id,FileLock(str(self.root/'locks'/f'{digest(study_id.encode())}.lock'),timeout=0))
        with lock:
            return method(self,study_id,*args,**kwargs)
    return guarded


class Service:
    def __init__(self, root: Path):
        self.root = root.resolve()
        for folder in ('uploads','input','output','evidence_matrix','backups','extracted_json','logs','locks'):
            (self.root/folder).mkdir(parents=True,exist_ok=True)
        self.db = Database(self.root/'history.sqlite3')
        self.settings = Settings.model_validate(self.db.meta('settings') or {})
        self.worker = None
        self.study_locks = {}
        self.logger = logging.getLogger(f'lea.{digest(str(self.root).encode())[:12]}')
        if not self.logger.handlers:
            handler = logging.FileHandler(self.root/'logs/application.log',encoding='utf-8')
            handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
            self.logger.addHandler(handler)
            self.logger.setLevel(logging.INFO)
        # A process-wide lock distinguishes a genuine interruption from a running worker.
        try:
            with FileLock(str(self.root/'processing.lock'),timeout=0):
                for row in self.db.all():
                    if row['status']=='processing':
                        self.db.set(row['id'],status='pending',error='Interrupted; resume reuses persisted checkpoints.')
                for batch in self.db.batches():
                    if batch['state']=='running':
                        self.db.batch_set(batch['id'],state='interrupted')
                matrix = self.matrix()
                if matrix:
                    matrix.recover()
        except Timeout:
            pass

    def matrix(self):
        info = self.db.meta('active_matrix')
        return Matrix(self.root,self.db,info) if info else None

    def settings_save(self, settings):
        if self.worker and self.worker.is_alive():
            raise ValueError('Stop the running batch before changing its configuration.')
        with FileLock(str(self.root/'processing.lock'),timeout=0):
            self.settings = settings
            self.db.meta('settings',settings.model_dump())

    def upload(self, name, data):
        path,filename,hash_ = store_upload(self.root/'uploads',name,data)
        return self.db.ingest(hash_,path,filename)

    def ingest_path(self, path):
        # Copy locally selected originals into immutable managed storage for restart safety.
        path = Path(path)
        if path.stat().st_size > 100*1024*1024:
            raise ValueError('PDF exceeds the 100 MB input limit.')
        return self.upload(path.name,path.read_bytes())

    def context(self, engine=None):
        instructions,vocabs,version,warnings = load_methodology(self.settings.methodology_dir,self.settings)
        matrix = self.matrix()
        plans = matrix.info['plans'] if matrix else []
        fields = fields_for(plans)
        catalog_path = Path(self.settings.methodology_dir)/'extraction_fields.json' if self.settings.methodology_dir else None
        if catalog_path and catalog_path.exists():
            custom_catalog = json.loads(catalog_path.read_text(encoding='utf-8-sig'))
            if not isinstance(custom_catalog,dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in custom_catalog.items()):
                raise ValueError('extraction_fields.json must map field identifiers to extraction instructions.')
            fields = {**{k:CATALOG[k] for k in BIB},**custom_catalog}
            for plan in plans:
                if plan['enabled']:
                    for header,key in plan['mappings'].items():
                        if key and not key.startswith('__'):
                            fields.setdefault(key,header+': '+plan['descriptions'].get(header,''))
        for key,definitions in vocabs.items():
            fields.setdefault(key,key.replace('_',' '))
            fields[key] += '\nAllowed labels and exact definitions: ' + json.dumps(definitions,ensure_ascii=False)
        if matrix:
            from .excel import inspect
            schema = inspect(matrix.path)
            # Documentation sheets and workbook descriptions guide custom coding too.
            documentation = [d for d in schema['details'] if any(p['sheet']==d['sheet'] and not p['enabled'] for p in plans)]
            instructions += '\nWORKBOOK DOCUMENTATION (coding instructions and examples, never evidence for the current article):\n' + json.dumps(documentation,ensure_ascii=False)
            active_definitions = [{'sheet':p['sheet'],'column_descriptions':p['descriptions'],'field_mappings':p['mappings'],
                                   'validations':next(d['validations'] for d in schema['details'] if d['sheet']==p['sheet'])}
                                  for p in plans if p['enabled']]
            instructions += '\nWORKBOOK FIELD DEFINITIONS AND CONTROLLED VALUES (use exact labels when evidence supports them; never invent facts to satisfy a validation):\n' + json.dumps(active_definitions,ensure_ascii=False)
        fingerprint = digest(json.dumps({'methodology':version,'instructions':instructions,'model':self.settings.model,'fields':fields,
                                         'prompt':SYSTEM,'pipeline_version':2,
                                         'provider_identity':getattr(engine,'cache_identity',self.settings.provider),
                                         'settings':self.settings.model_dump()},sort_keys=True).encode())
        return instructions,vocabs,fields,fingerprint,warnings

    def analyze(self, study_id, engine=None, force=False, password='', context=None):
        with FileLock(str(self.root/'processing.lock'),timeout=0):
            return self._analyze(study_id,engine,force,password,context)

    @study_guard
    def _analyze(self, study_id, engine=None, force=False, password='', context=None):
        engine = engine or provider_for(self.settings)
        study = self.db.get(study_id)
        instructions,vocabs,fields,version,warnings = context or self.context(engine)
        if study['record'] and study['config_version']==version and not force:
            return Record.model_validate_json(study['record'])
        self.db.set(study_id,status='processing',error=None,attempts=study['attempts']+1)
        self.db.event(study_id,'analysis_started',self.settings.model)
        try:
            path = Path(study['path'])
            if not path.resolve().is_relative_to((self.root/'uploads').resolve()):
                raise ValueError('PDF is outside managed storage.')
            if digest(path.read_bytes()) != study['hash']:
                raise ValueError('Managed PDF checksum changed. Re-ingest the original; cached evidence is not valid.')
            doc_json = self.db.checkpoint(study_id,version,'document') if not force else None
            doc = Document.from_json(doc_json) if doc_json else read_pdf(path,self.settings,password)
            self.db.checkpoint(study_id,version,'document',doc.json())
            claims,usage = [],[]
            segments = list(chunks(doc,self.settings.chunk_tokens))
            stages = [('bibliography',segments[0],{k:fields[k] for k in BIB})]
            scientific = {k:v for k,v in fields.items() if k not in CLASSIFY}
            classification = {k:fields[k] for k in CLASSIFY if k in fields}
            classification.update({k:fields[k] for k in vocabs})
            for i,segment in enumerate(segments):
                stages.append((f'science_{i}',segment,scientific))
                if classification:
                    stages.append((f'taxonomy_{i}',segment,classification))
            for stage,source,requested in stages:
                cached = self.db.checkpoint(study_id,version,stage) if not force else None
                if cached:
                    extracted = Extraction.model_validate(cached['extraction'])
                    statistics = cached['usage']
                else:
                    extracted,statistics = engine.extract(source,requested,instructions,stage)
                    self.db.checkpoint(study_id,version,stage,{'extraction':extracted.model_dump(mode='json'),'usage':statistics})
                # Classification is always interpretation even if an LLM labels it as fact.
                for c in extracted.fields:
                    if stage.startswith('taxonomy') and c.status not in (Status.MISSING,Status.NA,Status.AMBIGUOUS):
                        c.status = Status.INFERRED
                claims.extend(extracted.fields)
                usage.append(statistics)
                self.db.event(study_id,'stage_completed',stage)
                if stage=='bibliography' and not force and self.settings.duplicate_policy=='skip':
                    duplicate_id = self.db.duplicate(study_id,{c.field_id:c.value for c in extracted.fields})
                    if duplicate_id:
                        doc.warnings.append(f'Duplicate of {duplicate_id}: scientific extraction skipped by policy. Open the existing evidence record.')
                        break
            record = merge(claims,fields,doc,vocabs)
            record.usage = usage
            record.provider = getattr(engine,'name','injected-test-provider')
            record.simulated = getattr(engine,'simulated',True)
            record.model = getattr(engine,'model','injected-test-provider')
            record.config_version = version
            if record.simulated:
                record.document_warnings.append('SIMULATED output from a deterministic mock provider. No real language model analyzed this document.')
            record.document_warnings.extend(warnings)
            if study['record']:
                previous = Record.model_validate_json(study['record'])
                reviewed = {f.field_id:f for f in previous.fields if f.human_reviewed}
                record.fields = [reviewed.get(f.field_id,f) for f in record.fields]
                record.fields.extend(f for k,f in reviewed.items() if k not in fields)
            values = record.values()
            duplicate = self.db.duplicate(study_id,values)
            self.db.set(study_id,record=record.model_dump_json(),title=values.get('title',''),doi=values.get('doi',''),
                        year=values.get('year',''),model=record.model,config_version=version,
                        status='duplicate' if duplicate else 'analyzed',duplicate_of=duplicate,
                        review='pending',revision=study['revision']+1)
            atomic_json(self.root/'extracted_json'/f'{study_id}.json',record.model_dump(mode='json'))
            self.db.event(study_id,'analysis_complete','Duplicate' if duplicate else f'{len(record.concerns())} fields need verification')
            # Reanalysis never silently updates a previously inserted/reviewed value.
            matrix = self.matrix()
            if self.settings.auto_insert and not duplicate and matrix and not study['record']:
                if record.concerns() or record.document_warnings:
                    self.db.event(study_id,'auto_insert_held','Evidence concerns require human review.')
                else:
                    self.approve(study_id)
                    self.insert(study_id)
            return record
        except Exception as exc:
            error = safe_error(exc)
            self.db.set(study_id,status='failed',error=error)
            self.db.event(study_id,'analysis_failed',error)
            self.logger.error('%s: %s',study_id,error)
            raise

    def record(self, study_id):
        row = self.db.get(study_id)
        return Record.model_validate_json(row['record']) if row and row['record'] else None

    @study_guard
    def save_review(self, study_id, record: Record, note: str):
        if self.db.get(study_id)['status']=='processing':
            raise ValueError('Wait for this analysis to finish before saving a reviewed revision.')
        old = self.record(study_id)
        before = {f.field_id:f for f in old.fields}
        for f in record.fields:
            previous = before.get(f.field_id)
            if previous and (f.value != previous.value or f.human_reviewed != previous.human_reviewed or f.status != previous.status):
                self.db.correction(study_id,f.field_id,previous.value,f.value,note)
                f.original_value = previous.original_value or previous.value
                f.human_reviewed = True
        row = self.db.get(study_id)
        duplicate = self.db.duplicate(study_id,record.values())
        self.db.set(study_id,record=record.model_dump_json(),review='pending',revision=row['revision']+1,
                    duplicate_of=duplicate,status='duplicate' if duplicate else 'analyzed',
                    title=record.values().get('title',''),doi=record.values().get('doi',''),year=record.values().get('year',''))
        atomic_json(self.root/'extracted_json'/f'{study_id}.json',record.model_dump(mode='json'))
        self.db.event(study_id,'review_saved',note)

    def configure_matrix(self, source, plans):
        with FileLock(str(self.root/'processing.lock'),timeout=0):
            return Matrix.create(self.root,self.db,source,plans)

    def activate_matrix(self, info):
        with FileLock(str(self.root/'processing.lock'),timeout=0):
            self.db.meta('active_matrix',info)

    @study_guard
    def link_existing_matrix(self, study_id, existing_id, confirmed=False):
        if not confirmed:
            raise ValueError('Confirm the existing workbook identifier before linking.')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',existing_id):
            raise ValueError('Existing workbook ID contains unsafe filename characters. Use a simple stable identifier before linking.')
        with FileLock(str(self.root/'processing.lock'),timeout=0):
            matrix,record = self.matrix(),self.record(study_id)
            match = matrix.duplicate(record.values()) if matrix and record else None
            if not match or not match[0] or match[0]!=existing_id or match[0]==study_id:
                raise ValueError('The selected ID does not match a bibliographic duplicate in the active workbook.')
            self.db.rename_study(study_id,existing_id)
            atomic_json(self.root/'extracted_json'/f'{existing_id}.json',record.model_dump(mode='json'))
            self.db.event(existing_id,'linked_existing_workbook',f'Confirmed link from {study_id}; original workbook ID retained.')
            return existing_id

    @study_guard
    def approve(self, study_id, acknowledged=False):
        record,row = self.record(study_id),self.db.get(study_id)
        if not record or row['status'] not in ('analyzed','duplicate'):
            raise ValueError('A successful analysis is required before approval.')
        if row['duplicate_of']:
            raise ValueError('This is a duplicate. Open and update the existing study instead.')
        if (any(not f.human_reviewed for f in record.concerns()) or record.document_warnings) and not acknowledged:
            raise ValueError('Review the flagged fields and acknowledge the outstanding evidence/document warnings.')
        if record.values().get('title') in (None,'','Not reported'):
            raise ValueError('A verified article title is required before insertion.')
        self.db.set(study_id,review='approved')
        self.db.event(study_id,'approved','Outstanding warnings acknowledged' if acknowledged else '')

    @study_guard
    def reject(self, study_id):
        self.db.set(study_id,review='rejected')
        self.db.event(study_id,'rejected')

    @study_guard
    def insert(self, study_id, update=False):
        row = self.db.get(study_id)
        if row['review']!='approved' or row['duplicate_of']:
            raise ValueError('Approve a non-duplicate study before insertion.')
        if digest(Path(row['path']).read_bytes()) != row['hash']:
            raise ValueError('Managed PDF checksum changed; restore its original bytes before inserting source-linked evidence.')
        matrix = self.matrix()
        if not matrix:
            raise ValueError('Configure a real or clearly labeled demonstration workbook first.')
        rows = matrix.write(study_id,self.record(study_id),row['revision'],update)
        self.db.event(study_id,'matrix_updated',json.dumps(rows))
        return rows

    def new_batch(self, studies):
        batch_id = 'B-' + uuid.uuid4().hex[:16]
        self.db.create_batch(batch_id,list(dict.fromkeys(studies)))
        return batch_id

    def start_batch(self, batch_id, engine=None, retry_failed=False):
        if self.worker and self.worker.is_alive():
            raise ValueError('A batch is already running.')
        engine = engine or provider_for(self.settings)
        context = self.context(engine)
        self.db.batch_set(batch_id,cancel=False)
        self.worker = threading.Thread(target=self.run_batch,args=(batch_id,engine,retry_failed,context),daemon=True)
        self.worker.start()

    def run_batch(self, batch_id, engine, retry_failed=False, context=None):
        try:
            with FileLock(str(self.root/'processing.lock'),timeout=0):
                self.db.batch_set(batch_id,state='running')
                for item in self.db.batch_items(batch_id):
                    if self.db.cancelled(batch_id):
                        self.db.batch_set(batch_id,state='cancelled')
                        return
                    if item['state']=='completed' or (item['state']=='failed' and not retry_failed):
                        continue
                    self.db.batch_set(batch_id,study_id=item['study_id'],item_state='running')
                    try:
                        self._analyze(item['study_id'],engine,context=context)
                        self.db.batch_set(batch_id,study_id=item['study_id'],item_state='completed')
                    except Exception as exc:
                        self.db.batch_set(batch_id,study_id=item['study_id'],item_state='failed',error=safe_error(exc))
                failures = any(i['state']=='failed' for i in self.db.batch_items(batch_id))
                self.db.batch_set(batch_id,state='completed_with_failures' if failures else 'completed')
        except Timeout:
            self.db.batch_set(batch_id,state='waiting_for_worker')
        except Exception as exc:
            self.db.batch_set(batch_id,state='interrupted')
            self.logger.error('Batch %s: %s',batch_id,safe_error(exc))
