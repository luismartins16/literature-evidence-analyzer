from pathlib import Path
import json
import pytest
import pymupdf as fitz
from pydantic import ValidationError
from openpyxl import load_workbook
from src.ingestion import discover, store_upload
from src.pdf_processing import read_pdf, chunks, Document, Page, PDFError
from src.schemas import Claim, Evidence, Extraction, Status
from src.validation import merge
from src.workflows import Service
from src.excel import inspect, Matrix
from config.settings import Settings
from config.taxonomy import load_methodology
from conftest import pdf_bytes, FakeEngine


def test_single_ingestion_and_provenance(service):
    s = service.upload('../../test.pdf',pdf_bytes())
    row = service.db.get(s)
    assert Path(row['path']).parent==service.root/'uploads'
    assert row['filename']=='test.pdf'
    doc=read_pdf(Path(row['path']),service.settings)
    assert len(doc.pages)==1 and 'Forty participants' in doc.pages[0].text
    r=service.analyze(s,FakeEngine())
    assert r.values()['title']=='Test FRA Study'
    assert next(f for f in r.fields if f.field_id=='title').verification=='quote_matched'
    assert (service.root/'extracted_json'/f'{s}.json').exists()


def test_discovery(tmp_path):
    (tmp_path/'a.PDF').write_bytes(pdf_bytes())
    (tmp_path/'nested').mkdir()
    (tmp_path/'nested/b.pdf').write_bytes(pdf_bytes())
    (tmp_path/'ignore.txt').write_text('x')
    assert len(discover(str(tmp_path),False))==1
    assert len(discover(str(tmp_path),True))==2
    with pytest.raises(ValueError):
        discover('relative')


def test_hash_and_doi_duplicates(service):
    content=pdf_bytes()
    s=service.upload('one.pdf',content)
    assert service.upload('renamed.pdf',content)==s
    service.analyze(s,FakeEngine())
    second=service.upload('two.pdf',pdf_bytes(title='Same DOI; revised PDF'))
    service.analyze(second,FakeEngine(title='Same DOI; revised PDF'))
    assert service.db.get(second)['duplicate_of']==s
    with pytest.raises(ValueError,match='duplicate'):
        service.approve(second,True)


def test_title_year_duplicate(service):
    s=service.upload('one.pdf',pdf_bytes(doi='Not reported'))
    service.analyze(s,FakeEngine(doi='Not reported'))
    second=service.upload('two.pdf',pdf_bytes(doi=''))
    service.analyze(second,FakeEngine(doi='Not reported'))
    assert service.db.get(second)['duplicate_of']==s


def test_scanned_damaged_password(tmp_path):
    p=tmp_path/'scan.pdf'
    d=fitz.open();d.new_page();d.save(p);d.close()
    with pytest.raises(PDFError,match='Scanned'):
        read_pdf(p,Settings())
    p.write_bytes(b'not a PDF')
    with pytest.raises(PDFError,match='Damaged'):
        read_pdf(p,Settings())
    p.write_bytes(pdf_bytes())
    d=fitz.open(p)
    locked=tmp_path/'locked.pdf'
    d.save(locked,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw='secret',owner_pw='owner');d.close()
    with pytest.raises(PDFError,match='Password'):
        read_pdf(locked,Settings())
    assert read_pdf(locked,Settings(),'secret').pages


def test_structured_missing_and_ambiguous():
    with pytest.raises(ValidationError):
        Claim(field_id='participants',value='42',status=Status.MISSING,evidence=[],notes='')
    with pytest.raises(ValidationError):
        Extraction.model_validate({'fields':[],'invented_key':1})
    doc=Document([Page(0,'1','There were 40 participants. There were 42 participants.','Methods')],[])
    evidence=[Evidence(excerpt='There were 40 participants.',page_index=0,printed_page='1',section='Methods')]
    claims=[Claim(field_id='participants',value=v,status=Status.TEXT,evidence=evidence,notes='') for v in ['40','42']]
    record=merge(claims,{'participants':'n','sensor_types':'sensors'},doc,{})
    assert record.fields[0].status==Status.AMBIGUOUS
    assert record.fields[1].value=='Not reported'
    assert record.fields[0].warnings


def test_bad_quote_page_and_numbers():
    doc=Document([Page(0,'10','Forty participants.','Methods')],[])
    c=Claim(field_id='participants',value='100',status=Status.TEXT,evidence=[Evidence(excerpt='Invented text',page_index=9,printed_page='3',section='Methods')],notes='')
    r=merge([c],{'participants':'n'},doc,{})
    assert r.fields[0].verification=='mismatch'
    assert len(r.fields[0].warnings)>=2


def test_taxonomy_definitions_and_controlled_values(tmp_path):
    (tmp_path/'taxonomy.json').write_text(json.dumps({'controlled_vocabularies':{'validation_level':{'V1':'Subject-independent validation using LOSO.'}}}))
    instructions,vocabs,version,warnings=load_methodology(str(tmp_path),Settings())
    assert 'LOSO' in instructions
    doc=Document([Page(0,'1','LOSO validation','Methods')],[])
    c=Claim(field_id='validation_level',value='V9',status=Status.INFERRED,evidence=[Evidence(excerpt='LOSO validation',page_index=0,printed_page='1',section='Methods')],notes='')
    r=merge([c],{'validation_level':'level'},doc,vocabs)
    assert any('vocabulary' in w for w in r.fields[0].warnings)


def test_excel_mapping_preservation_append_update(service,template):
    before=template.read_bytes()
    s=service.upload('one.pdf',pdf_bytes())
    service.analyze(s,FakeEngine())
    service.approve(s,True)
    rows=service.insert(s)
    assert rows=={'A_Study':3,'E_Validation':3}
    assert template.read_bytes()==before
    matrix=service.matrix()
    w=load_workbook(matrix.path)
    assert w['A_Study']['A2'].value=='EXISTING'
    assert w['A_Study']['B3'].value=='Test FRA Study'
    assert w['A_Study']['D3'].value==2024
    assert w['A_Study']['F3'].value=='=D3+1'
    assert w['A_Study'].column_dimensions['B'].width==54
    assert w['A_Study'].tables['Studies'].ref=='A1:F3'
    assert w['PRISMA']['B2'].value==1
    assert 'C3' in w['E_Validation'].data_validations.dataValidation[0]
    service.insert(s)
    assert load_workbook(matrix.path)['A_Study'].max_row==3
    record=service.record(s)
    next(f for f in record.fields if f.field_id=='title').value='Corrected title'
    service.save_review(s,record,'Confirmed against the PDF')
    service.approve(s,True)
    with pytest.raises(ValueError,match='confirm'):
        service.insert(s)
    service.insert(s,update=True)
    assert load_workbook(matrix.path)['A_Study']['B3'].value=='Corrected title'
    assert list((service.root/'backups'/matrix.info['id']).glob('*.xlsx'))
    assert service.db.insertion(matrix.info['id'],s)['state']=='committed'


def test_existing_matrix_duplicate(service):
    s=service.upload('existing.pdf',pdf_bytes(title='Existing unrelated article',doi='10.5678/old',year='2020'))
    service.analyze(s,FakeEngine(title='Existing unrelated article',doi='10.5678/old',year='2020'))
    service.approve(s,True)
    with pytest.raises(ValueError,match='Duplicate already'):
        service.insert(s)


def test_link_and_update_imported_existing_study(service):
    s=service.upload('existing.pdf',pdf_bytes(title='Existing unrelated article',doi='10.5678/old',year='2020'))
    service.analyze(s,FakeEngine(title='Existing unrelated article',doi='10.5678/old',year='2020'))
    with pytest.raises(ValueError,match='Confirm'):
        service.link_existing_matrix(s,'EXISTING')
    new=service.link_existing_matrix(s,'EXISTING',True)
    service.approve(new,True)
    service.insert(new,update=True)
    assert service.db.get(s) is None
    assert service.db.get(new)['hash']
    assert load_workbook(service.matrix().path)['A_Study'].max_row==2


def test_another_review_catalog(service,tmp_path):
    folder=tmp_path/'configuration';folder.mkdir()
    (folder/'extraction_fields.json').write_text(json.dumps({'crop':'Crop studied, with source evidence.'}))
    service.settings.methodology_dir=str(folder)
    context=service.context()
    assert 'crop' in context[2]
    assert 'fra_objective' not in context[2]
    assert 'title' in context[2]


def test_checkpoint_resume_and_no_repeat(service):
    s=service.upload('one.pdf',pdf_bytes())
    broken=FakeEngine(fail_at='science_0')
    with pytest.raises(RuntimeError):
        service.analyze(s,broken)
    assert service.db.get(s)['status']=='failed'
    good=FakeEngine()
    service.analyze(s,good)
    assert 'bibliography' not in good.calls
    service.analyze(s,good)
    assert len(good.calls)==2
    restored=Service(service.root)
    assert restored.record(s).values()['title']=='Test FRA Study'
    restored.analyze(s,FakeEngine(fail_at='science_0'))


def test_human_corrections_survive_reanalysis(service):
    s=service.upload('one.pdf',pdf_bytes())
    service.analyze(s,FakeEngine())
    r=service.record(s)
    next(f for f in r.fields if f.field_id=='title').value='Human reviewed title'
    service.save_review(s,r,'Reviewed')
    service.analyze(s,FakeEngine(),force=True)
    assert service.record(s).values()['title']=='Human reviewed title'
    assert service.db.get(s)['review']=='pending'


def test_batch_failure_resume_and_cancel(service):
    good=service.upload('good.pdf',pdf_bytes())
    bad=service.upload('bad.pdf',b'broken')
    b=service.new_batch([good,bad])
    engine=FakeEngine()
    service.run_batch(b,engine)
    items=service.db.batch_items(b)
    assert [i['state'] for i in items]==['completed','failed']
    count=len(engine.calls)
    service.run_batch(b,engine,retry_failed=True)
    assert len(engine.calls)==count
    service.db.batch_set(b,cancel=True)
    service.run_batch(b,engine)
    assert service.db.batches()[0]['state']=='cancelled'


def test_restart_interrupted_processing(service):
    s=service.upload('one.pdf',pdf_bytes())
    service.db.set(s,status='processing')
    batch=service.new_batch([s])
    service.db.batch_set(batch,state='running',study_id=s,item_state='running')
    restored=Service(service.root)
    assert restored.db.get(s)['status']=='pending'
    assert restored.db.batches()[0]['state']=='interrupted'
    restored.run_batch(batch,FakeEngine())
    assert restored.db.batch_items(batch)[0]['state']=='completed'


def test_chunking_entire_document_no_truncation():
    paragraphs=[f'Section {i}: ' + 'method result information ' * 80 for i in range(20)]
    d=Document([Page(0,'1','\n\n'.join(paragraphs[:10]),'Methods'),Page(1,'2','\n\n'.join(paragraphs[10:]),'Results')],[])
    split=list(chunks(d,500))
    assert len(split)>2
    assert 'Section 0:' in ''.join(split)
    assert 'Section 19:' in ''.join(split)


def test_upload_formula_injection_and_outside_storage(service):
    from src.excel import value_for
    assert value_for('title',{'title':'=HYPERLINK("bad")'},'s').startswith("'")
    row=service.upload('a.pdf',pdf_bytes())
    path=Path(service.db.get(row)['path'])
    path.write_bytes(pdf_bytes(title='changed'))
    with pytest.raises(ValueError,match='checksum'):
        service.analyze(row,FakeEngine())


def test_auto_insert_policy_holds_flags(service):
    service.settings.auto_insert=True
    s=service.upload('a.pdf',pdf_bytes())
    service.analyze(s,FakeEngine())
    assert service.db.get(s)['review']=='pending'
    assert service.db.insertion(service.matrix().info['id'],s) is None


def test_unapproved_and_unsupported_validation(service):
    s=service.upload('a.pdf',pdf_bytes())
    service.analyze(s,FakeEngine())
    with pytest.raises(ValueError,match='Approve'):
        service.insert(s)
    r=service.record(s)
    next(f for f in r.fields if f.field_id=='validation_level').value='V9'
    service.save_review(s,r,'Invalid value test')
    service.approve(s,True)
    before=service.matrix().path.read_bytes()
    with pytest.raises(ValueError,match='vocabulary'):
        service.insert(s)
    assert service.matrix().path.read_bytes()==before


def test_crash_after_replace_before_db_commit(service,monkeypatch):
    s=service.upload('a.pdf',pdf_bytes())
    service.analyze(s,FakeEngine());service.approve(s,True)
    original=service.db.insertion
    def crash(matrix_id,study_id,revision=None,state=None,rows=None):
        if state=='committed':
            raise RuntimeError('Simulated crash after replace')
        return original(matrix_id,study_id,revision,state,rows)
    monkeypatch.setattr(service.db,'insertion',crash)
    with pytest.raises(RuntimeError):
        service.insert(s)
    restored=Service(service.root)
    assert restored.db.insertion(restored.matrix().info['id'],s)['state']=='committed'
    assert load_workbook(restored.matrix().path)['A_Study'].max_row==3


def test_thirty_pdfs_end_to_end_batch(service):
    ids=[]
    for i in range(30):
        ids.append(service.upload(f'{i}.pdf',pdf_bytes(title=f'Study number {i}',doi=f'10.1234/article{i}')))
    class DocumentEngine(FakeEngine):
        def extract(self,source,fields,methodology,stage):
            import re
            self.title=re.search(r'Study number \d+',source).group(0)
            self.doi=re.search(r'10\.1234/article\d+',source).group(0)
            return super().extract(source,fields,methodology,stage)
    b=service.new_batch(ids)
    service.run_batch(b,DocumentEngine())
    assert all(i['state']=='completed' for i in service.db.batch_items(b))
    for s in ids:
        service.approve(s,True);service.insert(s)
    restored=Service(service.root)
    restored.run_batch(b,FakeEngine(fail_at='bibliography'))
    w=load_workbook(restored.matrix().path)
    assert w['A_Study'].max_row==32
    assert len(set(w['A_Study'].cell(r,1).value for r in range(3,33)))==30
    assert w['E_Validation'].max_row==32


def test_concurrent_writers_preserve_rows(service):
    from concurrent.futures import ThreadPoolExecutor
    ids=[]
    for i in range(2):
        s=service.upload(f'{i}.pdf',pdf_bytes(title=f'Independent {i}',doi=f'10.1234/unique{i}'))
        service.analyze(s,FakeEngine(title=f'Independent {i}',doi=f'10.1234/unique{i}'))
        service.approve(s,True)
        ids.append(s)
    with ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(service.insert,ids))
    w=load_workbook(service.matrix().path)
    assert w['A_Study'].max_row==4
    assert {w['A_Study']['A3'].value,w['A_Study']['A4'].value}==set(ids)


def test_recovery_before_replace(service,monkeypatch):
    s=service.upload('a.pdf',pdf_bytes())
    service.analyze(s,FakeEngine());service.approve(s,True)
    before=service.matrix().path.read_bytes()
    with monkeypatch.context() as context:
        def failure(*args):
            raise PermissionError('Injected locked workbook')
        context.setattr('src.excel.os.replace',failure)
        with pytest.raises(PermissionError):
            service.insert(s)
    assert service.matrix().path.read_bytes()==before
    restored=Service(service.root)
    assert restored.db.insertion(restored.matrix().info['id'],s)['state']=='committed'


def test_duplicate_policy_skips_costly_science(service):
    s=service.upload('original.pdf',pdf_bytes())
    service.analyze(s,FakeEngine())
    second=service.upload('reformatted.pdf',pdf_bytes(title='Reformatted article'))
    engine=FakeEngine(title='Reformatted article')
    service.analyze(second,engine)
    assert engine.calls==['bibliography']
    engine=FakeEngine(title='Reformatted article')
    service.analyze(second,engine,force=True)
    assert 'science_0' in engine.calls


def test_unsafe_imported_identifier_is_rejected(service):
    with pytest.raises(ValueError,match='unsafe'):
        service.link_existing_matrix('s','../../outside',True)


def test_unicode_token_boundaries_do_not_damage_source(monkeypatch):
    import re
    class ByteTokens:
        def encode(self,text):
            return list(text.encode('utf-8'))
        def decode_bytes(self,tokens):
            return bytes(tokens)
    monkeypatch.setattr('src.pdf_processing.encoder',lambda:ByteTokens())
    text='αβ😀'*1000
    document=Document([Page(0,'',text,'Methods')],[])
    output='\n\n'.join(chunks(document,500))
    reconstructed=re.sub(r'\[PDF PAGE INDEX[^\n]*\]\n','',output).replace('\n','')
    assert reconstructed==text
    assert '\ufffd' not in output
