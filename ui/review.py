from pathlib import Path
import streamlit as st
from config.fields import GROUPS
from src.schemas import Status, Record
from src.pdf_processing import page_preview
from src.utils import safe_error


def groups(service, record):
    result,assigned = {},set()
    matrix = service.matrix()
    if matrix:
        for plan in matrix.info['plans']:
            if plan['enabled']:
                keys = set(plan['mappings'].values())
                result[plan['sheet']] = [f for f in record.fields if f.field_id in keys and f.field_id not in assigned]
                assigned.update(keys)
    for name,words in GROUPS.items():
        fields = [f for f in record.fields if f.field_id in words.split() and f.field_id not in assigned]
        if fields:
            result[name] = fields
            assigned.update(f.field_id for f in fields)
    other = [f for f in record.fields if f.field_id not in assigned]
    if other:
        result['Additional fields'] = other
    return {k:v for k,v in result.items() if v}


def review(service, study_id):
    row,record = service.db.get(study_id),service.record(study_id)
    st.subheader(row['title'] or row['filename'])
    st.caption(f"{row['filename']} · {study_id} · {row['status']} · Review: {row['review']}")
    if row['doi'] and row['doi'] != 'Not reported':
        st.write('DOI: ' + row['doi'])
    if row['error']:
        st.error(row['error'])
    if row['duplicate_of']:
        st.warning(f"Duplicate of {row['duplicate_of']}. This record cannot be inserted separately.")
        if st.button('View existing record',key='existing_'+study_id):
            st.session_state['selected_review'] = row['duplicate_of']
            st.session_state['single_id'] = row['duplicate_of']
            st.session_state.pop('queue_study',None)
            st.rerun()
    if not record:
        st.info('No completed extraction is available yet.')
        return
    st.caption(f'Provider: {record.provider} · Model: {record.model} · Configuration: {record.config_version[:12]}')
    if record.simulated is True:
        st.warning('SIMULATED / MOCKED EXTRACTION. No real language model generated these results.')
    elif record.simulated is None:
        st.warning('Output provenance is unknown; inspect the processing history before using it.')
    supported = sum(f.verification=='quote_matched' for f in record.fields)
    missing = sum(f.status==Status.MISSING for f in record.fields)
    c1,c2,c3 = st.columns(3)
    c1.metric('Quotes matched to text',supported)
    c2.metric('Not reported',missing)
    c3.metric('Fields requiring review',len(record.concerns()))
    st.caption('Quote matching checks textual provenance. It does not independently verify that a claim is scientifically correct.')
    for warning in record.document_warnings:
        st.warning(warning)
    edited = record.model_copy(deep=True)
    lookup = {f.field_id:f for f in edited.fields}
    for name,fields in groups(service,record).items():
        with st.expander(name,expanded=name==next(iter(groups(service,record)))):
            table = [{'Field':f.field_id,'Value':f.value,'Evidence status':f.status.value,
                      'Human checked':f.human_reviewed,'Verification':f.verification,
                      'Warnings':' '.join(f.warnings)} for f in fields]
            changed = st.data_editor(table,key=f'edit_{study_id}_{row["revision"]}_{name}',
                                     hide_index=True,width='stretch',disabled=['Field','Verification','Warnings'],
                                     column_config={'Evidence status':st.column_config.SelectboxColumn(options=[s.value for s in Status]),
                                                    'Value':st.column_config.TextColumn(width='large'),
                                                    'Human checked':st.column_config.CheckboxColumn()})
            for item in changed:
                f = lookup[item['Field']]
                f.value = item['Value'] or ''
                f.status = Status(item['Evidence status'])
                f.human_reviewed = bool(item['Human checked'])
    note = st.text_input('Correction / review note',key='note_'+study_id)
    if st.button('Save reviewed fields',key='save_'+study_id):
        try:
            edited = Record.model_validate(edited.model_dump())
            service.save_review(study_id,edited,note)
            st.success('Saved. Approve this revision before synchronizing it to the workbook.')
            st.rerun()
        except Exception as exc:
            st.error(safe_error(exc))
    st.subheader('Source evidence')
    selected = st.selectbox('Inspect field',record.fields,format_func=lambda f:f.field_id.replace('_',' '),key='evidence_'+study_id)
    st.write(selected.value)
    st.caption(selected.status.value + ' · ' + selected.verification)
    if selected.notes:
        st.write(selected.notes)
    for warning in selected.warnings:
        st.warning(warning)
    if selected.evidence:
        ev = st.selectbox('Supporting passage',selected.evidence,format_func=lambda e:f'PDF page {e.page_index+1} · label {e.printed_page or "unknown"} · {e.section}',key='passage_'+study_id+'_'+selected.field_id)
        st.text(ev.excerpt)
        if st.checkbox('Show source page',key='preview_'+study_id):
            try:
                password = st.text_input('Password for encrypted page preview',type='password',key='page_password_'+study_id)
                st.image(page_preview(Path(row['path']),ev.page_index,password),width='stretch')
            except Exception as exc:
                st.warning('Page preview unavailable: ' + safe_error(exc) + '. Download the original PDF to inspect it.')
    else:
        st.info('No supporting passage for this field.')
    path = Path(row['path'])
    if path.exists():
        st.download_button('Download original PDF',path.read_bytes(),file_name=row['filename'],mime='application/pdf',key='pdf_'+study_id)
    st.download_button('Download evidence record',record.model_dump_json(indent=2),file_name=study_id+'.json',mime='application/json',key='json_'+study_id)
    st.subheader('Approval')
    st.caption('Save field edits before approval. Approval applies to the saved revision.')
    acknowledged = st.checkbox('I reviewed and accept the outstanding evidence and document warnings',key='ack_'+study_id)
    matrix = service.matrix()
    previous = service.db.insertion(matrix.info['id'],study_id) if matrix else None
    try:
        existing = matrix.duplicate(record.values()) if matrix else None
    except Exception as exc:
        st.warning(safe_error(exc))
        existing = None
    if existing and existing[0] and existing[0]!=study_id:
        st.warning(f'Bibliographic duplicate in workbook: {existing[0]}, {existing[1]} row {existing[2]}.')
        if service.db.get(existing[0]):
            if st.button('Open the existing workbook study',key='open_matrix_duplicate_'+study_id):
                st.session_state['selected_review'] = existing[0]
                st.session_state['single_id'] = existing[0]
                st.session_state.pop('queue_study',None)
                st.rerun()
        else:
            link = st.checkbox('I confirm this is the same study and want to retain that workbook Study_ID',key='link_ack_'+study_id)
            if st.button('Link to existing workbook Study_ID',disabled=not link,key='link_'+study_id):
                try:
                    new_id = service.link_existing_matrix(study_id,existing[0],link)
                    st.session_state['selected_review'] = new_id
                    st.session_state['single_id'] = new_id
                    st.session_state.pop('queue_study',None)
                    st.rerun()
                except Exception as exc:
                    st.error(safe_error(exc))
    update = st.checkbox('Synchronize this saved revision to its existing workbook rows',key='update_'+study_id) if previous or (existing and existing[0]==study_id) else False
    cols = st.columns(3)
    if cols[0].button('Approve saved revision',key='approve_'+study_id):
        try:
            service.approve(study_id,acknowledged)
            st.success('Approved.')
            st.rerun()
        except Exception as exc:
            st.error(safe_error(exc))
    if cols[1].button('Add to Evidence Matrix',key='insert_'+study_id):
        try:
            service.approve(study_id,acknowledged)
            rows = service.insert(study_id,update)
            st.success('Workbook saved: ' + ', '.join(f'{s} row {r}' for s,r in rows.items()))
        except Exception as exc:
            st.error(safe_error(exc))
    if cols[2].button('Reject',key='reject_'+study_id):
        service.reject(study_id)
        st.rerun()
    stats = [{'stage':u.get('stage',''),'model':u.get('model',''),
              'input_tokens':u.get('input_tokens',0),'output_tokens':u.get('output_tokens',0),
              'total_tokens':u.get('total_tokens',0)} for u in record.usage]
    with st.expander('Provider usage and provenance'):
        st.dataframe(stats,hide_index=True,width='stretch')
        st.caption('Mock token counts and costs are unavailable, not zero-valued measurements. Real token counts are recorded only when the provider returns them. No cost is invented.')
