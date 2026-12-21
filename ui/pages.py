from pathlib import Path
from copy import deepcopy
import json
import os
import streamlit as st
from openpyxl import load_workbook
from config.settings import Settings, ROOT
from config.fields import CATALOG
from config.taxonomy import load_methodology
from src.schemas import Status
from src.providers import provider_for
from src.ingestion import discover, store_upload
from src.excel import inspect, Matrix
from src.utils import safe_error, atomic_json
from .review import review


def api_engine(service):
    return provider_for(service.settings)


def dashboard(service):
    rows = service.db.all()
    st.title('Literature Evidence Analyzer')
    st.write('Extract scientific evidence, inspect its sources, and maintain your review matrix.')
    st.info('Experimental educational prototype, developed with significant AI assistance. Real LLM extraction has not been validated.')
    if service.settings.provider=='mock':
        st.warning('OFFLINE MOCK MODE: outputs are simulated fixture responses, not model-generated scientific findings.')
    if st.button('Load fictional offline demonstration'):
        try:
            from src.demo import prepare_demo
            sample = prepare_demo(service.root/'fictional_example')
            settings = service.settings.model_copy(update={'provider':'mock','allow_external':False,'methodology_dir':str(sample['configuration'])})
            service.settings_save(settings)
            from src.excel import inspect
            service.configure_matrix(sample['matrix'],inspect(sample['matrix'])['plans'])
            study_id = service.ingest_path(sample['pdf'])
            service.analyze(study_id)
            st.session_state['single_id'] = study_id
            st.success('SIMULATED example loaded. Open Single Article to inspect, review and export it.')
        except Exception as exc:
            st.error(safe_error(exc))
    matrix = service.matrix()
    inserted = {r['id'] for r in rows if matrix and (service.db.insertion(matrix.info['id'],r['id']) or {}).get('state')=='committed'}
    metrics = [('Identified',len(rows)),('Analyzed',sum(bool(r['record']) for r in rows)),
               ('Pending',sum(r['status'] in ('pending','processing') for r in rows)),
               ('Verification pending',sum(bool(r['record']) and r['review']=='pending' for r in rows)),
               ('Approved',sum(r['review']=='approved' for r in rows)),('In matrix',len(inserted)),
               ('Failed',sum(r['status']=='failed' for r in rows)),('Duplicates',sum(r['status']=='duplicate' for r in rows))]
    for offset in (0,4):
        for col,(label,count) in zip(st.columns(4),metrics[offset:offset+4]):
            col.metric(label,count)
    if rows:
        st.progress(sum(bool(r['record']) for r in rows)/len(rows),text='Articles with completed extraction')
    if not matrix:
        st.info('Connect your workbook in Evidence Matrix. Analysis can run before mapping; mapped custom fields require reanalysis afterward.')
    st.subheader('Recent activity')
    st.dataframe(service.db.recent(),hide_index=True,width='stretch')


def single(service):
    st.title('Single Article')
    st.caption('Offline mock mode: simulated fixture processing, no network.' if service.settings.provider=='mock' else 'Explicit analysis sends article text and review configuration to OpenAI and may incur costs.')
    upload = st.file_uploader('Drag a scientific PDF here',type=['pdf'],key='single_upload')
    password = st.text_input('PDF password (only if required)',type='password',key='pdf_password')
    force = st.checkbox('Reanalyze cached results (real provider may incur costs)',value=service.settings.duplicate_policy=='reanalyze')
    if st.button('Analyze Article',type='primary',disabled=upload is None):
        try:
            study_id = service.upload(upload.name,upload.getvalue())
            st.session_state['single_id'] = study_id
            with st.spinner('Reading full text, extracting evidence, checking provenance…'):
                service.analyze(study_id,api_engine(service),force,password)
            st.success('Analysis saved. Review the extracted fields below.')
        except Exception as exc:
            st.error(safe_error(exc))
    study_id = st.session_state.get('single_id')
    if study_id:
        review(service,study_id)


@st.fragment(run_every=2)
def batch_monitor(service, batch_id):
    items = service.db.batch_items(batch_id)
    batch = next((b for b in service.db.batches() if b['id']==batch_id),None)
    st.caption('Batch status: ' + (batch['state'] if batch else 'unknown'))
    done = sum(i['state'] in ('completed','failed') for i in items)
    st.progress(done/max(1,len(items)),text=f'{done} / {len(items)} articles finished')
    st.dataframe([{k:i[k] for k in ('filename','state','status','review','error')} for i in items],hide_index=True,width='stretch')
    if st.button('Cancel after current article',key='cancel_'+batch_id):
        service.db.batch_set(batch_id,cancel=True)
        st.info('Cancellation requested. The current article finishes and its result is retained.')


def bulk(service, study_ids, prefix):
    eligible = [s for s in study_ids if service.db.get(s)['record'] and not service.db.get(s)['duplicate_of']]
    selected = st.multiselect('Select studies for approval',eligible,format_func=lambda s:service.db.get(s)['title'] or service.db.get(s)['filename'],key=prefix+'_selection')
    ack = st.checkbox('I reviewed the selected studies and accept any remaining evidence warnings',key=prefix+'_ack')
    action = st.radio('Bulk action',['Approve','Approve and insert'],horizontal=True,key=prefix+'_action')
    if st.button('Apply to selected studies',disabled=not selected,key=prefix+'_apply'):
        results = []
        for study_id in selected:
            try:
                service.approve(study_id,ack)
                if action=='Approve and insert':
                    service.insert(study_id)
                results.append({'Study_ID':study_id,'Result':'Approved' if action=='Approve' else 'Inserted'})
            except Exception as exc:
                results.append({'Study_ID':study_id,'Result':safe_error(exc)})
        st.dataframe(results,hide_index=True,width='stretch')


def batch(service):
    st.title('Batch Processing')
    st.caption('Browser directory uploads copy files into managed storage. Local paths refer to directories accessible to this Python server.')
    mode = st.radio('Input source',['Local folder','Upload multiple PDFs','Upload directory'],horizontal=True)
    studies = []
    if mode=='Local folder':
        folder = st.text_input('Absolute PDF directory',value=service.settings.pdf_folder)
        recursive = st.checkbox('Include subdirectories',value=True)
        if st.button('Discover PDFs'):
            try:
                st.session_state['discovered'] = [str(p) for p in discover(folder,recursive)]
            except Exception as exc:
                st.error(safe_error(exc))
        paths = st.session_state.get('discovered',[])
        all_files = st.checkbox('Select all discovered PDFs',value=True)
        chosen = st.multiselect('PDFs to analyze',paths,default=paths if all_files else [],key='local_selection_'+str(all_files))
        if st.button('Create batch from selection',disabled=not chosen):
            errors = []
            for path in chosen:
                try:
                    studies.append(service.ingest_path(path))
                except Exception as exc:
                    errors.append({'file':path,'error':safe_error(exc)})
            if errors:
                st.dataframe(errors,hide_index=True)
    else:
        uploads = st.file_uploader('Choose PDFs or directory',type=['pdf'],accept_multiple_files='directory' if mode=='Upload directory' else True,key='batch_upload_'+mode)
        selected = st.multiselect('Uploaded PDFs to analyze',list(range(len(uploads))),default=list(range(len(uploads))),format_func=lambda i:uploads[i].name)
        if st.button('Create upload batch',disabled=not selected):
            for i in selected:
                try:
                    studies.append(service.upload(uploads[i].name,uploads[i].getvalue()))
                except Exception as exc:
                    st.error(uploads[i].name + ': ' + safe_error(exc))
    if studies:
        st.session_state['batch_id'] = service.new_batch(studies)
        st.success('Batch created. Start processing below.')
    batches = service.db.batches()
    if not batches:
        return
    ids = [b['id'] for b in batches]
    selected_id = st.session_state.get('batch_id',ids[0])
    batch_id = st.selectbox('Saved batches',ids,index=ids.index(selected_id) if selected_id in ids else 0,format_func=lambda b:b+' · '+next(x['state'] for x in batches if x['id']==b))
    st.session_state['batch_id'] = batch_id
    retry = st.checkbox('Retry failed items when resuming')
    if st.button('Start / Resume Batch',type='primary'):
        try:
            service.start_batch(batch_id,api_engine(service),retry)
        except Exception as exc:
            st.error(safe_error(exc))
    batch_monitor(service,batch_id)
    st.subheader('Approve completed studies')
    bulk(service,[i['study_id'] for i in service.db.batch_items(batch_id)],'batch_bulk_'+batch_id)


def queue(service):
    st.title('Review Queue')
    rows = service.db.all()
    status = st.multiselect('Processing status',sorted(set(r['status'] for r in rows)))
    approval = st.multiselect('Approval status',['pending','approved','rejected'])
    evidence = st.selectbox('Evidence filter',['All','Missing information','Ambiguous fields','Verification warnings'])
    selected_rows = []
    for r in rows:
        if not r['record'] or (status and r['status'] not in status) or (approval and r['review'] not in approval):
            continue
        record = service.record(r['id'])
        if evidence=='Missing information' and not any(f.status==Status.MISSING for f in record.fields):
            continue
        if evidence=='Ambiguous fields' and not any(f.status==Status.AMBIGUOUS for f in record.fields):
            continue
        if evidence=='Verification warnings' and not record.concerns() and not record.document_warnings:
            continue
        selected_rows.append(r)
    st.dataframe([{k:r[k] for k in ('id','filename','title','status','review','duplicate_of')} for r in selected_rows],hide_index=True,width='stretch')
    if not selected_rows:
        st.info('No studies match these filters.')
        return
    ids = [r['id'] for r in selected_rows]
    selected = st.session_state.get('selected_review')
    study_id = st.selectbox('Open study',ids,index=ids.index(selected) if selected in ids else 0,format_func=lambda s:service.db.get(s)['title'] or service.db.get(s)['filename'],key='queue_study')
    st.session_state['selected_review'] = study_id
    if st.button('Reanalyze this study (additional API usage)'):
        try:
            with st.spinner('Reanalyzing; saved human corrections will be retained…'):
                service.analyze(study_id,api_engine(service),force=True)
            st.rerun()
        except Exception as exc:
            st.error(safe_error(exc))
    review(service,study_id)
    with st.expander('Bulk review and approval'):
        bulk(service,ids,'queue_bulk')


def matrix_page(service):
    st.title('Evidence Matrix')
    st.caption('Original workbooks are immutable templates. All updates go into a new managed working copy.')
    source_mode = st.radio('Template source',['Local .xlsx path','Upload workbook'],horizontal=True)
    default_path = ''
    source = None
    if source_mode=='Local .xlsx path':
        path = st.text_input('Absolute template workbook path',value=str(default_path))
        if st.button('Inspect workbook'):
            try:
                source = Path(path)
                if not source.is_absolute():
                    raise ValueError('Use an absolute workbook path.')
                st.session_state['matrix_schema'] = inspect(source)
                st.session_state['matrix_source'] = str(source)
            except Exception as exc:
                st.error(safe_error(exc))
    else:
        upload = st.file_uploader('Template workbook',type=['xlsx'])
        if st.button('Inspect uploaded workbook',disabled=upload is None):
            try:
                source,_,_ = store_upload(service.root/'input',upload.name,upload.getvalue(),'.xlsx')
                st.session_state['matrix_schema'] = inspect(source)
                st.session_state['matrix_source'] = str(source)
            except Exception as exc:
                st.error(safe_error(exc))
    schema = st.session_state.get('matrix_schema')
    if schema:
        st.subheader('Detected structure and field mappings')
        for warning in schema['warnings']:
            st.warning(warning)
        if schema['unsupported']:
            st.error('Unsupported features block edits: ' + '; '.join(schema['unsupported']))
        plans = deepcopy(schema['plans'])
        overrides = {}
        custom_options = []
        config_dir = Path(service.settings.methodology_dir) if service.settings.methodology_dir else None
        if config_dir:
            try:
                catalog_file = config_dir/'extraction_fields.json'
                taxonomy_file = config_dir/'taxonomy.json'
                if catalog_file.exists():
                    custom_options.extend(json.loads(catalog_file.read_text(encoding='utf-8-sig')))
                if taxonomy_file.exists():
                    custom_options.extend(json.loads(taxonomy_file.read_text(encoding='utf-8-sig')).get('controlled_vocabularies',{}))
            except Exception as exc:
                st.error('Cannot read custom mapping fields: ' + safe_error(exc))
        for p in plans:
            detail = next(d for d in schema['details'] if d['sheet']==p['sheet'])
            with st.expander(p['sheet']):
                st.caption(p['purpose'])
                st.dataframe(detail['preview'],hide_index=True,width='stretch')
                st.write('Tables: ' + ', '.join(t['name']+' '+t['ref'] for t in detail['tables']))
                st.write('Merged ranges: ' + ', '.join(detail['merged_headers']))
                st.write('Formula cells: ' + ', '.join(detail['formula_cells'][:50]))
                if detail['validations']:
                    st.dataframe(detail['validations'],hide_index=True,width='stretch')
                if not p['columns']:
                    continue
                enabled = st.checkbox('This sheet contains per-study records; enable writes',value=p['enabled'],key='enable_'+schema['template_hash']+p['sheet'])
                p['enabled'] = enabled
                overrides[p['sheet']] = int(st.number_input('Header row',min_value=1,value=max(1,p['header_row']),key='header_'+schema['template_hash']+p['sheet']))
                st.caption('Descriptions are excluded from data rows. Apply header overrides below before creating the working copy.')
                p['data_start'] = int(st.number_input('First data row',min_value=p['header_row']+1,value=p['data_start'],key='start_'+schema['template_hash']+p['sheet']))
                id_options = ['']+list(p['columns'])
                p['id_column'] = st.selectbox('Stable Study_ID column (explicit choice required)',id_options,index=id_options.index(p['id_column']),key='id_'+schema['template_hash']+p['sheet'])
                st.caption('Select an existing stable identifier column explicitly. Documentation and synthesis sheets stay manual.')
                mapping_rows = []
                for header,key in p['mappings'].items():
                    key = '__study_id__' if header==p['id_column'] else ('' if key=='__study_id__' else key)
                    mapping_rows.append({'Workbook column':header,'Extracted field':key,'Description':p['descriptions'].get(header,'')})
                options = sorted(set(['','__study_id__']+list(CATALOG)+list(p['mappings'].values())+custom_options))
                edited = st.data_editor(mapping_rows,hide_index=True,width='stretch',disabled=['Workbook column','Description'],key='map_'+schema['template_hash']+p['sheet']+p['id_column'],column_config={'Extracted field':st.column_config.SelectboxColumn(options=options,required=False)})
                p['mappings'] = {r['Workbook column']:r['Extracted field'] or '' for r in edited}
        if st.button('Apply header row overrides and rediscover columns'):
            try:
                st.session_state['matrix_schema'] = inspect(Path(st.session_state['matrix_source']),overrides)
                # Header changes require fresh mapping widget state.
                for key in list(st.session_state):
                    if key.startswith(('enable_','start_','id_','map_')):
                        del st.session_state[key]
                st.rerun()
            except Exception as exc:
                st.error(safe_error(exc))
        if st.button('Create managed working copy with these mappings',type='primary',disabled=bool(schema['unsupported'])):
            try:
                matrix = service.configure_matrix(Path(st.session_state['matrix_source']),plans)
                st.success('Working copy created: ' + matrix.path.name)
            except Exception as exc:
                st.error(safe_error(exc))
    matrices = service.db.meta('matrices') or []
    if matrices:
        active = service.db.meta('active_matrix')
        selected = st.selectbox('Saved working matrices',[m['id'] for m in matrices],index=[m['id'] for m in matrices].index(active['id']),format_func=lambda i:next(Path(m['source']).name+' · '+i[:8] for m in matrices if m['id']==i))
        if st.button('Activate selected matrix'):
            try:
                service.activate_matrix(next(m for m in matrices if m['id']==selected))
                st.rerun()
            except Exception as exc:
                st.error(safe_error(exc))
    matrix = service.matrix()
    if not matrix:
        st.info('No matrix configured. Load the fictional demonstration from Dashboard, or inspect your own workbook.')
        return
    st.subheader('Current working workbook')
    st.caption(str(matrix.path))
    if not matrix.path.exists():
        st.error('Working workbook is missing. Restore a backup to the managed path.')
        return
    if st.button('Edit mappings using a new copy of this working workbook'):
        st.session_state['matrix_source'] = str(matrix.path)
        st.session_state['matrix_schema'] = inspect(matrix.path)
        st.rerun()
    workbook = load_workbook(matrix.path,read_only=True,data_only=False)
    try:
        sheet_name = st.selectbox('Preview worksheet',workbook.sheetnames)
        filter_text = st.text_input('Filter visible rows (contains text)')
        preview = []
        for row in workbook[sheet_name].values:
            values = [str(v) if v is not None else '' for v in row]
            if filter_text.casefold() in ' '.join(values).casefold():
                preview.append(values)
            if len(preview)>=300:
                break
        st.dataframe(preview,hide_index=True,width='stretch')
    finally:
        workbook.close()
    st.download_button('Download updated Evidence Matrix',matrix.path.read_bytes(),file_name='Updated_Evidence_Matrix.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    with st.expander('Mappings for the active workbook'):
        for p in matrix.info['plans']:
            if p['enabled']:
                st.write(p['sheet'])
                st.dataframe([{'Column':k,'Field':v} for k,v in p['mappings'].items()],hide_index=True)
    backups = sorted((service.root/'backups'/matrix.info['id']).glob('*.xlsx'),reverse=True)
    with st.expander('Backup versions'):
        if backups:
            backup = st.selectbox('Backup',backups,format_func=lambda p:p.name)
            st.download_button('Download backup',backup.read_bytes(),file_name=backup.name)
        else:
            st.caption('A backup is created before every workbook write.')


def settings_page(service):
    st.title('Settings')
    configured = bool(os.getenv('OPENAI_API_KEY'))
    st.info('OpenAI API key configured.' if configured else 'OpenAI API key not configured.')
    st.caption('Credentials are read only from OPENAI_API_KEY in the process environment or your ignored .env file. No credential entry is provided in the UI.')
    current = service.settings
    with st.form('settings_form'):
        provider = st.selectbox('Extraction provider',['mock','openai'],index=['mock','openai'].index(current.provider))
        external = st.checkbox('I explicitly allow article text and configured methodology to be sent to OpenAI when I request analysis',value=current.allow_external)
        model = st.text_input('OpenAI model',current.model)
        methodology = st.text_input('Methodology documents directory',current.methodology_dir)
        pdf_folder = st.text_input('Default PDF directory',current.pdf_folder)
        auto = st.checkbox('Automatically insert eligible analyses',current.auto_insert)
        st.caption('Automatic insertion holds records with evidence/document warnings. They remain in the review queue.')
        policy = st.selectbox('Cached duplicate processing policy',['skip','reanalyze'],index=['skip','reanalyze'].index(current.duplicate_policy))
        retries = st.number_input('Maximum transient retries',0,8,current.max_retries)
        timeout = st.number_input('API timeout (seconds)',10,600,current.timeout)
        chunk = st.number_input('Conservative chunk budget (UTF-8 byte upper bound)',500,30000,current.chunk_tokens)
        context = st.number_input('Conservative request budget (set below model context limit)',4000,200000,current.context_tokens)
        output = st.number_input('Maximum response tokens',1000,60000,current.max_output_tokens)
        ocr = st.checkbox('Local Tesseract OCR fallback',current.ocr)
        language = st.text_input('OCR language',current.ocr_language)
        tessdata = st.text_input('Tesseract tessdata directory (optional)',current.tessdata)
        save = st.form_submit_button('Save settings')
    directory = st.text_input('Managed data and output directory',value=str(service.root))
    st.caption('Changing this opens a separate workspace. Existing data stays in the previous directory. Template selection is configured in Evidence Matrix.')
    if st.button('Use this data/output workspace'):
        try:
            chosen = Path(directory).expanduser()
            if not chosen.is_absolute():
                raise ValueError('Choose an absolute directory.')
            if service.worker and service.worker.is_alive():
                raise ValueError('Cancel the running batch before switching workspaces.')
            chosen.mkdir(parents=True,exist_ok=True)
            atomic_json(ROOT/'config/local_workspace.json',{'data_dir':str(chosen.resolve())})
            st.rerun()
        except Exception as exc:
            st.error(safe_error(exc))
    if save:
        try:
            settings = Settings(provider=provider,allow_external=external,model=model,methodology_dir=methodology,pdf_folder=pdf_folder,auto_insert=auto,
                                duplicate_policy=policy,max_retries=retries,timeout=timeout,chunk_tokens=chunk,
                                context_tokens=context,max_output_tokens=output,ocr=ocr,ocr_language=language,tessdata=tessdata)
            service.settings_save(settings)
            st.success('Settings saved. Existing results remain available; analysis caching uses the configuration version.')
        except Exception as exc:
            st.error(safe_error(exc))
    if st.button('Inspect methodology configuration'):
        try:
            instructions,vocabs,version,warnings = load_methodology(service.settings.methodology_dir,service.settings)
            st.write(f'{len(instructions):,} characters loaded · configuration {version[:12]}')
            for warning in warnings:
                st.warning(warning)
            st.text_area('Loaded review instructions',instructions,height=300,disabled=True)
            if vocabs:
                st.dataframe([{'Field':field,'Label':label,'Definition':definition} for field,labels in vocabs.items() for label,definition in labels.items()],hide_index=True)
        except Exception as exc:
            st.error(safe_error(exc))
