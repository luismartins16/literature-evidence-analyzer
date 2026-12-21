from pathlib import Path
from streamlit.testing.v1 import AppTest
from conftest import pdf_bytes, FakeEngine


def test_six_screens_and_review_insertion(service,monkeypatch):
    monkeypatch.setenv('LEA_DATA_DIR',str(service.root))
    s=service.upload('interface.pdf',pdf_bytes())
    service.analyze(s,FakeEngine())
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=20).run()
    assert not at.exception
    for page in ['Batch Processing','Evidence Matrix','Review Queue','Settings']:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, [e.message for e in at.exception]
    at.session_state['single_id']=s
    at.sidebar.radio[0].set_value('Single Article').run()
    assert not at.exception
    at.checkbox(key='ack_'+s).check().run()
    at.button(key='insert_'+s).click().run()
    assert not at.exception
    assert service.db.insertion(service.matrix().info['id'],s)['state']=='committed'


def test_workbook_inspection_ui(service,template,monkeypatch):
    monkeypatch.setenv('LEA_DATA_DIR',str(service.root))
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=20).run()
    at.sidebar.radio[0].set_value('Evidence Matrix').run()
    next(t for t in at.text_input if t.label=='Absolute template workbook path').set_value(str(template)).run()
    next(b for b in at.button if b.label=='Inspect workbook').click().run()
    assert not at.exception
    assert any(c.label=='This sheet contains per-study records; enable writes' for c in at.checkbox)


def test_dashboard_offline_demo_without_api_key(service,monkeypatch):
    monkeypatch.setenv('LEA_DATA_DIR',str(service.root))
    monkeypatch.delenv('OPENAI_API_KEY',raising=False)
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=30).run()
    next(b for b in at.button if b.label=='Load fictional offline demonstration').click().run()
    assert not at.exception, [e.message for e in at.exception]
    study=at.session_state['single_id']
    assert service.db.get(study)['status']=='analyzed'
    assert service.record(study).simulated is True
    at.sidebar.radio[0].set_value('Single Article').run()
    assert not at.exception
    assert any('SIMULATED' in w.value for w in at.warning)
