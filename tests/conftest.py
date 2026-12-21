from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pymupdf as fitz
import pytest
import os
import socket
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table
from src.schemas import Claim, Evidence, Extraction, Status
from src.workflows import Service
from src.excel import inspect, Matrix


def pytest_addoption(parser):
    parser.addoption('--run-live',action='store_true',default=False,help='Explicitly allow opted-in live integration tests (may incur costs).')


def pytest_collection_modifyitems(config,items):
    ready = config.getoption('--run-live') and os.getenv('LEA_LIVE_API_TEST')=='1' and bool(os.getenv('OPENAI_API_KEY'))
    for item in items:
        if item.get_closest_marker('live') and not ready:
            item.add_marker(pytest.mark.skip(reason='Live test disabled: needs --run-live, LEA_LIVE_API_TEST=1 and an environment API key.'))


@pytest.fixture(autouse=True)
def block_external_network(request,monkeypatch):
    if request.node.get_closest_marker('live'):
        return
    original_connect,original_ex,original_dns = socket.socket.connect,socket.socket.connect_ex,socket.getaddrinfo
    local = {'127.0.0.1','::1','localhost'}
    def connect(sock,address):
        if isinstance(address,tuple) and address[0] not in local:
            raise AssertionError('External network access is forbidden in offline tests.')
        return original_connect(sock,address)
    def connect_ex(sock,address):
        if isinstance(address,tuple) and address[0] not in local:
            raise AssertionError('External network access is forbidden in offline tests.')
        return original_ex(sock,address)
    def dns(host,*args,**kwargs):
        if host not in local and host is not None:
            raise AssertionError('External DNS access is forbidden in offline tests.')
        return original_dns(host,*args,**kwargs)
    monkeypatch.setattr(socket.socket,'connect',connect)
    monkeypatch.setattr(socket.socket,'connect_ex',connect_ex)
    monkeypatch.setattr(socket,'getaddrinfo',dns)


def pdf_bytes(title='Test FRA Study',doi='10.1234/example',year='2024'):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_textbox(fitz.Rect(50,50,550,750),f'{title}\nAlice Researcher\n{year}\nDOI: {doi}\n\nAbstract\nWe assess fall risk in older adults.\n\nMethods\nForty participants wore an IMU. We used leave-one-subject-out validation.\n\nResults\nThe random forest achieved accuracy 81% in older adults under LOSO.\n\nDiscussion\nExternal validation was not performed.\n\nConclusion\nClinical studies are needed.',fontsize=12)
    result = doc.tobytes()
    doc.close()
    return result


class FakeEngine:
    def __init__(self, title='Test FRA Study', doi='10.1234/example', year='2024', fail_at=None):
        self.title,self.doi,self.year = title,doi,year
        self.calls = []
        self.fail_at = fail_at

    def extract(self,source,fields,methodology,stage):
        self.calls.append(stage)
        if self.fail_at == stage:
            raise RuntimeError('Injected transient failure')
        values = {'title':self.title,'doi':self.doi,'year':self.year,'authors':'Alice Researcher',
                  'validation':'leave-one-subject-out validation','validation_level':'V1',
                  'performance_metrics':'random forest; older adults; LOSO; accuracy 81%'}
        quotes = {'validation_level':'We used leave-one-subject-out validation.',
                  'performance_metrics':'The random forest achieved accuracy 81% in older adults under LOSO.'}
        claims = []
        for key in fields:
            if key in values:
                ev = Evidence(excerpt=quotes.get(key,values[key]),page_index=0,printed_page=None,section='Methods' if key.startswith('validation') else 'Results')
                claims.append(Claim(field_id=key,value=values[key],status=Status.TEXT,evidence=[ev],notes=''))
            else:
                claims.append(Claim(field_id=key,value='Not reported',status=Status.MISSING,evidence=[],notes=''))
        return Extraction(fields=claims),{'stage':stage,'model':'mock','input_tokens':10,'output_tokens':10,'total_tokens':20}


@pytest.fixture
def template(tmp_path):
    path = tmp_path/'original.xlsx'
    w = Workbook()
    a = w.active
    a.title = 'A_Study'
    a.append(['Study_ID','Title','DOI','Year','Authors','Computed'])
    a.append(['EXISTING','Existing unrelated article','10.5678/old',2020,'Existing Author','=D2+1'])
    a['A1'].font = Font(bold=True)
    a['A2'].fill = PatternFill('solid',fgColor='AABBCC')
    a.column_dimensions['B'].width=54
    a.freeze_panes='B2'
    a.add_table(Table(displayName='Studies',ref='A1:F2'))
    v = w.create_sheet('E_Validation')
    v.append(['Study_ID','Validation','Validation level','Performance metrics'])
    v.append(['EXISTING','hold-out','V0','Not reported'])
    dv = DataValidation(type='list',formula1='"V0,V1,V2,V3,V4,Not reported"')
    dv.add('C2')
    v.add_data_validation(dv)
    docs = w.create_sheet('PRISMA')
    docs.append(['Stage','Count'])
    docs.append(['Included',1])
    w.save(path)
    return path


@pytest.fixture
def service(tmp_path,template):
    s = Service(tmp_path/'state')
    s.settings.methodology_dir=''
    s.settings_save(s.settings)
    plans=inspect(template)['plans']
    plans[0]['mappings']['Computed']=''
    Matrix.create(s.root,s.db,template,plans)
    return s
