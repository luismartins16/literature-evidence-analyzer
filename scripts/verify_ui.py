from pathlib import Path
import sys
import faulthandler
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
faulthandler.dump_traceback_later(30)
from streamlit.testing.v1 import AppTest

print('Starting Streamlit UI verification',flush=True)
app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=20).run()
print('Dashboard:',[e.message for e in app.exception],flush=True)
for page in ['Single Article','Batch Processing','Evidence Matrix','Review Queue','Settings']:
    app.sidebar.radio[0].set_value(page).run()
    print(page,[e.message for e in app.exception],flush=True)
    assert not app.exception
faulthandler.cancel_dump_traceback_later()
