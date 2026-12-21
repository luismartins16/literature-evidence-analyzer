"""Schema discovery and conservative, atomic edits to managed workbook copies."""
from pathlib import Path
from copy import copy
from dataclasses import dataclass, asdict
import json
import os
import re
import shutil
import tempfile
import uuid
import warnings
import zipfile
from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.formula.translate import Translator
from openpyxl.worksheet.cell_range import CellRange
from filelock import FileLock
from config.fields import CATALOG, ALIASES
from .utils import digest, normalized, title_key, doi_key, atomic_bytes, now, safe_error

ID_NAMES = {'study_id','study id','studyid','article id'}
RESERVED = re.compile(r'readme|read me|research.*metadata|prisma|methodolog|codebook|synthesis|master.*kb|review analysis|query|search|registry|dedup|screening', re.I)


@dataclass
class SheetPlan:
    sheet: str
    header_row: int
    data_start: int
    columns: dict
    descriptions: dict
    id_column: str
    mappings: dict
    enabled: bool
    table: str = ''
    purpose: str = ''


def custom_field(sheet, header):
    return 'workbook_' + digest((sheet + '\0' + header).encode())[:16]


def inspect(path: Path, header_overrides=None):
    if path.suffix.lower() != '.xlsx':
        raise ValueError('Only .xlsx workbooks are supported; macro-enabled files require a separate preservation workflow.')
    unsupported, notes, plans, details = [], [], [], []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if any(x in name.lower() for x in ('slicer','activex','vba','pivot','externalinks','signatures','embeddings')):
                unsupported.append(name)
            if name.endswith('.xml') and any(x in name for x in ('worksheets/', 'drawings/')):
                xml = archive.read(name)
                if b'extLst' in xml or b'<xdr:sp>' in xml or b'<xdr:grpSp>' in xml:
                    unsupported.append(f'{name}: extension or drawing shape')
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        workbook = load_workbook(path)
        notes.extend(str(w.message) for w in caught)
    for sheet in workbook.worksheets:
        tables = list(sheet.tables.values())
        header = range_boundaries(tables[0].ref)[1] if len(tables) == 1 else 0
        if not header:
            candidates = []
            for row in sheet.iter_rows(max_row=min(sheet.max_row, 50)):
                texts = [c.value for c in row if isinstance(c.value, str) and c.value.strip()]
                if len(texts) >= 2:
                    score = len(texts) + (20 if any(normalized(t) in ID_NAMES or normalized(t) == 'campo' for t in texts) else 0)
                    candidates.append((score, -row[0].row))
            if candidates:
                header = -max(candidates)[1]
        if header_overrides and sheet.title in header_overrides:
            header = int(header_overrides[sheet.title])
        cols = {str(c.value).strip(): c.column for c in sheet[header] if c.value is not None and str(c.value).strip()} if header else {}
        if len(tables) == 1:
            first,_,last,_ = range_boundaries(tables[0].ref)
            cols = {k:v for k,v in cols.items() if first <= v <= last}
        id_column = next((k for k in cols if normalized(k) in ID_NAMES), '')
        start = header + 1
        descriptions = {}
        if header and normalized(sheet.cell(start, min(cols.values()) if cols else 1).value).startswith(('sub-cabeçalho','description','descrição')):
            descriptions = {k: str(sheet.cell(start,c).value or '') for k,c in cols.items()}
            start += 1
        mappings = {}
        for name in cols:
            n = normalized(name)
            canonical = n.replace(' ', '_')
            mappings[name] = '__study_id__' if name == id_column else ALIASES.get(n, canonical if canonical in CATALOG else custom_field(sheet.title,name))
            if any(sheet.cell(r,cols[name]).data_type=='f' for r in range(start,sheet.max_row+1)):
                mappings[name] = ''
        reserved = bool(RESERVED.search(sheet.title))
        enabled = bool(id_column and not reserved and not sheet.protection.sheet and len(tables) <= 1)
        plans.append(asdict(SheetPlan(sheet.title,header,start,cols,descriptions,id_column,mappings,enabled,
                                     tables[0].name if len(tables)==1 else '',
                                     'Documentation / methodology / synthesis: manual' if reserved else 'Candidate article table; confirm identifier and mapping')))
        details.append({'sheet':sheet.title,'rows':sheet.max_row,'columns':sheet.max_column,
                        'tables':[{'name':t.name,'ref':t.ref,'totals':bool(t.totalsRowCount)} for t in tables],
                        'merged_headers':[str(r) for r in sheet.merged_cells.ranges],
                        'validations':[{'ranges':str(v.sqref),'type':v.type,'formula1':v.formula1,'formula2':v.formula2,
                                        'allowed_values':_list_allowed(workbook,v) if v.type=='list' else None} for v in sheet.data_validations.dataValidation],
                        'formula_cells':[c.coordinate for row in sheet for c in row if c.data_type=='f'],
                        'preview':[[str(c.value) if c.value is not None else '' for c in row] for row in sheet.iter_rows(max_row=min(12,sheet.max_row))],
                        'documentation':[[str(c.value) if c.value is not None else '' for c in row] for row in sheet] if reserved else []})
    names = {n:d.attr_text for n,d in workbook.defined_names.items()}
    workbook.close()
    return {'plans':plans,'details':details,'defined_names':names,'warnings':notes,
            'unsupported':sorted(set(unsupported)),'template_hash':digest(path.read_bytes())}


def fields_for(plans):
    fields = dict(CATALOG)
    for plan in plans:
        if not plan['enabled']:
            continue
        for header, field in plan['mappings'].items():
            if field and not field.startswith('__'):
                fields.setdefault(field, f"{plan['sheet']} / {header}: {plan['descriptions'].get(header, '')}")
    return fields


def validate_plans(path: Path, plans):
    schema = inspect(path)
    if schema['unsupported']:
        raise ValueError('Workbook includes unsupported preservation features: ' + '; '.join(schema['unsupported']))
    workbook = load_workbook(path)
    try:
        active = [p for p in plans if p['enabled']]
        if not active:
            raise ValueError('Enable at least one confirmed per-study table and map its stable identifier.')
        for p in active:
            sheet = workbook[p['sheet']]
            if RESERVED.search(p['sheet']):
                raise ValueError(f"{p['sheet']} is a manually maintained sheet; automatic population is disabled.")
            if sheet.protection.sheet or len(sheet.tables)>1:
                raise ValueError(f"{p['sheet']}: protected or multiple-table sheet requires a dedicated mapping strategy.")
            if p['id_column'] not in p['columns'] or p['mappings'].get(p['id_column']) != '__study_id__':
                raise ValueError(f"{p['sheet']}: map one stable Study_ID column.")
            if list(p['mappings'].values()).count('__study_id__') != 1:
                raise ValueError('Each table requires exactly one stable identifier column.')
            if p['data_start'] <= p['header_row']:
                raise ValueError('Data must start below headers.')
            for header,col in p['columns'].items():
                if str(sheet.cell(p['header_row'],col).value).strip() != header:
                    raise ValueError(f"Schema changed: {p['sheet']} / {header}.")
            header_values = [sheet.cell(p['header_row'],col).value for col in p['columns'].values()]
            if len(header_values) != len(set(header_values)):
                raise ValueError('Duplicate column headers require manual disambiguation.')
            if any(r.min_row<=p['header_row']<=r.max_row for r in sheet.merged_cells.ranges):
                raise ValueError('Select the individual column-header row below merged headings.')
            if p['table'] and sheet.tables[p['table']].totalsRowCount:
                raise ValueError('Tables with totals rows need a dedicated insertion strategy.')
    finally:
        workbook.close()


def value_for(key, values, study_id):
    if key == '__study_id__':
        return study_id
    if not key:
        return None
    value = values.get(key, 'Not reported')
    # Untrusted model/user values must remain literal Excel strings, never formulas.
    if isinstance(value,str) and value.startswith(('=','+','-','@')):
        value = "'" + value
    if len(str(value)) > 32767:
        raise ValueError(f'Field {key} exceeds Excel cell size; shorten it during review.')
    if key in ('year','participants','sensor_count') and re.fullmatch(r'\d+', str(value)):
        return int(value)
    return value


def matching_study(workbook, plans, values):
    doi = doi_key(values.get('doi'))
    title,year = title_key(values.get('title')), str(values.get('year',''))
    for p in plans:
        if not p['enabled']:
            continue
        cols = {v:p['columns'][k] for k,v in p['mappings'].items() if v}
        sheet = workbook[p['sheet']]
        for row in range(p['data_start'],sheet.max_row+1):
            found = False
            if doi and doi != 'not reported' and 'doi' in cols:
                found = doi_key(sheet.cell(row,cols['doi']).value) == doi
            if not found and title and title != 'notreported' and 'title' in cols and 'year' in cols and year not in ('','Not reported'):
                found = title_key(sheet.cell(row,cols['title']).value) == title and str(sheet.cell(row,cols['year']).value) == year
            if found:
                return str(sheet.cell(row,p['columns'][p['id_column']]).value or ''), p['sheet'], row
    return None


def _list_allowed(workbook, validation):
    formula = validation.formula1 or ''
    if formula.startswith('"') and formula.endswith('"'):
        return formula[1:-1].split(',')
    formula = formula.lstrip('=')
    if formula in workbook.defined_names:
        destinations = list(workbook.defined_names[formula].destinations)
    elif '!' in formula:
        sh,ref = formula.rsplit('!',1)
        destinations = [(sh.strip("'"),ref)]
    else:
        return None
    result = []
    try:
        for sh,ref in destinations:
            for row in workbook[sh][ref]:
                for cell in row:
                    if cell.value is not None:
                        result.append(str(cell.value))
        return result
    except (KeyError,ValueError,TypeError):
        return None


def _validate_cell(workbook, sheet, cell, source_row):
    for v in sheet.data_validations.dataValidation:
        previous = sheet.cell(source_row,cell.column).coordinate
        if cell.coordinate not in v and previous not in v:
            continue
        value = cell.value
        if v.type == 'list':
            allowed = _list_allowed(workbook,v)
            if allowed is None:
                raise ValueError(f'{sheet.title}/{cell.coordinate}: dynamic validation cannot be safely evaluated locally.')
            if value not in (None,'') and str(value) not in allowed:
                raise ValueError(f'{sheet.title}/{cell.coordinate}: {value!r} is outside the controlled vocabulary {allowed}. Review the mapping/value.')
        elif v.type in ('whole','decimal') and value not in (None,''):
            try:
                number = float(value)
                if v.type == 'whole' and not number.is_integer():
                    raise ValueError()
                a,b = float(v.formula1),float(v.formula2) if v.formula2 else None
                ops = {'between':lambda:a<=number<=b,'notBetween':lambda:not a<=number<=b,'equal':lambda:number==a,'notEqual':lambda:number!=a,'lessThan':lambda:number<a,'lessThanOrEqual':lambda:number<=a,'greaterThan':lambda:number>a,'greaterThanOrEqual':lambda:number>=a}
                if not ops.get(v.operator or 'between',lambda:False)():
                    raise ValueError()
            except (ValueError,TypeError):
                raise ValueError(f'{sheet.title}/{cell.coordinate}: incompatible numeric validation. Review the value or leave this column unmapped.')
        elif v.type not in (None,'list','whole','decimal'):
            raise ValueError(f'{sheet.title}/{cell.coordinate}: validation {v.type} requires manual handling; leave this column unmapped.')
        if cell.coordinate not in v:
            v.add(cell.coordinate)


class Matrix:
    def __init__(self, root: Path, db, info: dict):
        self.root,self.db,self.info = root,db,info
        self.path = Path(info['working'])
        if not self.path.resolve().is_relative_to((root/'output').resolve()):
            raise ValueError('Working workbook must stay in the managed output directory.')

    @classmethod
    def create(cls, root, db, source: Path, plans):
        validate_plans(source,plans)
        matrix_id = uuid.uuid4().hex
        template = root/'evidence_matrix'/f'{matrix_id}_template.xlsx'
        working = root/'output'/f'{matrix_id}_Evidence_Matrix.xlsx'
        data = source.read_bytes()
        atomic_bytes(template,data)
        atomic_bytes(working,data)
        info = {'id':matrix_id,'source':str(source.resolve()),'template':str(template),
                'working':str(working),'plans':plans,'template_hash':digest(data)}
        matrices = db.meta('matrices') or []
        db.meta('matrices',matrices+[info])
        db.meta('active_matrix',info)
        return cls(root,db,info)

    def duplicate(self, values):
        with FileLock(str(self.path)+'.lock',timeout=30):
            workbook = load_workbook(self.path)
            try:
                return matching_study(workbook,self.info['plans'],values)
            finally:
                workbook.close()

    def write(self, study_id, record, revision, update=False):
        with FileLock(str(self.path)+'.lock',timeout=30):
            validate_plans(self.path,self.info['plans'])
            workbook = load_workbook(self.path)
            rows = {}
            values = record.values()
            previous = self.db.insertion(self.info['id'],study_id)
            try:
                duplicate = matching_study(workbook,self.info['plans'],values)
                if duplicate and duplicate[0] != study_id:
                    raise ValueError(f'Duplicate already in workbook: Study_ID {duplicate[0] or "(missing ID)"}, {duplicate[1]} row {duplicate[2]}. Open the existing study to update it.')
                for p in self.info['plans']:
                    if not p['enabled']:
                        continue
                    sheet = workbook[p['sheet']]
                    id_col = p['columns'][p['id_column']]
                    found = [r for r in range(p['data_start'],sheet.max_row+1) if str(sheet.cell(r,id_col).value or '') == study_id]
                    if len(found)>1:
                        raise ValueError(f'{p["sheet"]}: duplicated stable identifier requires manual repair.')
                    if found:
                        row = found[0]
                        if not update:
                            same = all(sheet.cell(row,p['columns'][header]).value == value_for(key,values,study_id)
                                       for header,key in p['mappings'].items() if key)
                            if not same:
                                raise ValueError('Study already exists with different values. Explicitly confirm synchronization of corrections.')
                    else:
                        occupied = [r for r in range(p['data_start'],sheet.max_row+1)
                                    if any(sheet.cell(r,c).value is not None and sheet.cell(r,c).data_type != 'f' for c in p['columns'].values())]
                        row = max(occupied,default=p['data_start']-1)+1
                    source_row = max(p['data_start'],row-1)
                    # Extend styles/formulas only from article data, never from description rows.
                    if not found and row != source_row:
                        for col in p['columns'].values():
                            src,dst = sheet.cell(source_row,col),sheet.cell(row,col)
                            dst._style = copy(src._style)
                            dst.alignment = copy(src.alignment)
                            dst.number_format = src.number_format
                            if src.data_type=='f' and dst.value is None:
                                dst.value = Translator(src.value,origin=src.coordinate).translate_formula(dst.coordinate)
                        sheet.row_dimensions[row].height = sheet.row_dimensions[source_row].height
                    for header,key in p['mappings'].items():
                        if not key:
                            continue
                        cell = sheet.cell(row,p['columns'][header])
                        if cell.data_type == 'f':
                            raise ValueError(f'{p["sheet"]}/{header}: formula column must be left unmapped.')
                        cell.value = value_for(key,values,study_id)
                        _validate_cell(workbook,sheet,cell,source_row)
                    provenance = ('SIMULATED / MOCKED; no real LLM analysis.' if record.simulated else
                                  'REAL PROVIDER OUTPUT; requires human scientific review.' if record.simulated is False else
                                  'PROVIDER PROVENANCE UNKNOWN.')
                    provenance += f' Provider: {record.provider}; model: {record.model}.'
                    identifier = sheet.cell(row,id_col)
                    prior_note = identifier.comment.text if identifier.comment else ''
                    identifier.comment = Comment((prior_note+'\n'+provenance).strip() if provenance not in prior_note else prior_note,'Literature Evidence Analyzer')
                    if p['table']:
                        table = sheet.tables[p['table']]
                        a,b,c,d = range_boundaries(table.ref)
                        if row>d:
                            table.ref = f'{get_column_letter(a)}{b}:{get_column_letter(c)}{row}'
                            if table.autoFilter:
                                table.autoFilter.ref = table.ref
                    rows[p['sheet']] = row
                self.db.insertion(self.info['id'],study_id,revision,'writing',rows)
                if record.simulated:
                    description = workbook.properties.description or ''
                    if 'Contains SIMULATED' not in description:
                        workbook.properties.description = (description+'\nContains SIMULATED / MOCKED records; see Study_ID cell notes.').strip()
                backup = self.root/'backups'/self.info['id']/f'{now().replace(":","-")}_{uuid.uuid4().hex[:8]}.xlsx'
                backup.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(self.path,backup)
                fd,temp = tempfile.mkstemp(dir=self.path.parent,suffix='.xlsx')
                os.close(fd)
                try:
                    workbook.save(temp)
                    # Reopen output and check values before replacing the working copy.
                    check = load_workbook(temp)
                    for p in self.info['plans']:
                        if p['enabled']:
                            assert check[p['sheet']].cell(rows[p['sheet']],p['columns'][p['id_column']]).value == study_id
                    check.close()
                    with open(temp,'r+b') as stream:
                        os.fsync(stream.fileno())
                    os.replace(temp,self.path)
                finally:
                    Path(temp).unlink(missing_ok=True)
                self.db.insertion(self.info['id'],study_id,revision,'committed',rows)
                return rows
            finally:
                workbook.close()

    def recover(self):
        # If replacement succeeded but SQLite commit was interrupted, reconcile IDs.
        # Revision remains marked writing when values differ, so retry is safe.
        with self.db.connect() as db:
            pending = [dict(r) for r in db.execute('SELECT * FROM insertions WHERE matrix_id=? AND state=?', (self.info['id'],'writing'))]
        for operation in pending:
            study = self.db.get(operation['study_id'])
            if study and study['record'] and study['review']=='approved' and study['revision']==operation['revision']:
                from .schemas import Record
                try:
                    self.write(study['id'],Record.model_validate_json(study['record']),study['revision'])
                except Exception as exc:
                    self.db.event(study['id'],'insertion_recovery_pending',safe_error(exc))
