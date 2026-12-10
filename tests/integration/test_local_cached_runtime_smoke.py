"""Opt-in cached local semantic + parser smoke, no DB/model downloads."""
import asyncio
import os
import pytest

pytestmark=pytest.mark.skipif(os.environ.get('RUN_HANDOFF_REAL_RUNTIME')!='1',reason='Set RUN_HANDOFF_REAL_RUNTIME=1 for real cached local runtime')


def test_synthetic_real_cached_model_and_native_parsers(tmp_path):
    from scripts.real_runtime_smoke import run,write_report
    value=asyncio.run(run())
    write_report(tmp_path/'runtime.json',value)
    cases={row['name']:row for row in value['cases']}
    for name in ['real_model','pipeline_text','pipeline_pdf','pipeline_docx','skill_duration_publication_gate']:
        assert cases[name]['status']=='PASSED',cases[name]
    if value.get('ocr_discovery',{}).get('tessdata'):
        assert cases['pipeline_scanned_pdf']['status']=='PASSED',cases['pipeline_scanned_pdf']
    # A missing native OCR dependency is a disclosed runtime gap, never a fake pass.
    assert cases['native_ocr_eng_vie']['status'] in ('PASSED','NOT_VERIFIED'),cases['native_ocr_eng_vie']
