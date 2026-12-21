"""Reproducible, network-blocked demonstration using only original fictional content."""
from pathlib import Path
import argparse
from contextlib import contextmanager
import json
import re
import socket
import textwrap
from unittest.mock import patch
import pymupdf
from config.settings import ROOT
from .utils import atomic_json


@contextmanager
def no_network():
    def blocked(*args, **kwargs):
        raise RuntimeError('Offline demonstration blocks all network access.')
    with patch.object(socket,'create_connection',blocked), patch.object(socket,'getaddrinfo',blocked), patch.object(socket.socket,'connect',blocked), patch.object(socket.socket,'connect_ex',blocked):
        yield


def prepare_demo(output: Path):
    from scripts.create_demo import create
    output = Path(output).resolve()
    output.mkdir(parents=True,exist_ok=True)
    pdf, matrix, configuration = output/'SIMULATED_article.pdf', output/'SIMULATED_template.xlsx', output/'review_config'
    configuration.mkdir(exist_ok=True)
    source = (ROOT/'examples/fictional_study.md').read_text(encoding='utf-8')
    if not pdf.exists():
        document = pymupdf.open()
        sections = re.split(r'^## (.+)$',source,flags=re.M)
        for i in range(1,len(sections),2):
            page = document.new_page()
            title, body = sections[i:i+2]
            lines=[]
            for line in body.strip().splitlines():
                lines.extend([line] if line.startswith('DEMO_FIELD ') else textwrap.wrap(line,width=88) or [''])
            text = 'SIMULATED FICTIONAL DOCUMENT - NOT SCIENTIFIC EVIDENCE\n\n'+title+'\n\n'+'\n'.join(lines)
            remaining = page.insert_textbox(pymupdf.Rect(45,45,550,750),text,fontsize=9)
            if remaining<0:
                raise ValueError('Fictional fixture page overflow.')
            page.insert_text((45,790),f'SIM-{(i+1)//2}',fontsize=9)
        document.set_page_labels([{'startpage':0,'prefix':'SIM-','style':'D','firstpagenum':1}])
        document.save(pdf)
        document.close()
    if not matrix.exists():
        create(matrix)
    fields = {'participants':'Participant count in the fictional fixture.',
              'sensor_types':'Fictional sensor signal description.',
              'objective':'Purpose of the fictional document.',
              'validation':'Fictional split described in the fixture.',
              'performance_metrics':'Keep toy model, split and fixture constant together.',
              'author_limitations':'Limitations explicitly stated in the fictional document.'}
    atomic_json(configuration/'extraction_fields.json',fields)
    return {'pdf':pdf,'matrix':matrix,'configuration':configuration}


def run_demo(output: Path, failure=None):
    from .workflows import Service
    from .excel import inspect
    from .mock_provider import MockProvider
    with no_network():
        sample = prepare_demo(output)
        service = Service(Path(output)/'state')
        service.settings = service.settings.model_copy(update={'provider':'mock','allow_external':False,'methodology_dir':str(sample['configuration'])})
        service.settings_save(service.settings)
        if not service.matrix():
            service.configure_matrix(sample['matrix'],inspect(sample['matrix'])['plans'])
        study = service.ingest_path(sample['pdf'])
        provider = MockProvider(service.settings,failure=failure)
        record = service.analyze(study,provider,force=bool(failure))
        expected = json.loads((ROOT/'examples/expected.json').read_text(encoding='utf-8'))
        if not failure:
            for key,value in expected['values'].items():
                if record.values().get(key)!=value:
                    raise AssertionError(f'Fictional fixture mismatch: {key}')
        held = any(f.verification=='mismatch' for f in record.fields)
        rows = {}
        if not held:
            service.approve(study,acknowledged=True)
            rows = service.insert(study)
        manifest = {'simulated':True,'provider':record.provider,'model':record.model,
                    'external_requests':0,'study_id':study,'rows':rows,
                    'evidence_json':str(Path('state/extracted_json')/(study+'.json')),
                    'workbook':str(service.matrix().path.relative_to(Path(output).resolve())),
                    'prompt_count_this_run':len(provider.requests),
                    'review_status':'held_for_evidence_review' if held else 'approved_fixture_only',
                    'fields_requiring_review':len(record.concerns()),
                    'request_transcript':'simulated_requests.json',
                    'note':'Mocked extraction of a fictional document. No model quality or clinical performance is measured.'}
        from .schemas import Extraction
        atomic_json(Path(output)/'simulated_requests.json',{'simulated':True,'response_schema':Extraction.model_json_schema(),
                    'requests':[{'stage':p.stage,'messages':p.messages(),'mocked_response':response}
                                for p,response in zip(provider.requests,provider.responses)]})
        atomic_json(Path(output)/'SIMULATED_manifest.json',manifest)
        return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('demo-output'))
    parser.add_argument('--simulate-error',choices=['timeout','rate_limit','invalid_json','missing_fields','invalid_reference','unsupported_quote'])
    args = parser.parse_args()
    try:
        print(json.dumps(run_demo(args.output,args.simulate_error),indent=2))
    except Exception as exc:
        from .utils import safe_error
        parser.exit(1,'SIMULATED demonstration failure: '+safe_error(exc)+'\n')


if __name__=='__main__':
    main()
