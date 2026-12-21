from pathlib import Path
import streamlit as st
from config.settings import data_root
from src.workflows import Service
from ui import pages

st.set_page_config(page_title='Literature Evidence Analyzer',page_icon='📚',layout='wide')


@st.cache_resource
def get_service(root):
    return Service(Path(root))


service = get_service(str(data_root()))
with st.sidebar:
    st.header('Evidence Analyzer')
    page = st.radio('Workspace',['Dashboard','Single Article','Batch Processing','Evidence Matrix','Review Queue','Settings'])
    st.caption('Local research workspace')
    matrix = service.matrix()
    st.caption('Matrix: ' + (Path(matrix.info['source']).name if matrix else 'not configured'))
routes = {'Dashboard':pages.dashboard,'Single Article':pages.single,'Batch Processing':pages.batch,
          'Evidence Matrix':pages.matrix_page,'Review Queue':pages.queue,'Settings':pages.settings_page}
routes[page](service)
