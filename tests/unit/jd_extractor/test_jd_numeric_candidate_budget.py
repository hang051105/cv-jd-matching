"""Reject overlong numeric regions before costly tail parsing, preserving compact objects."""
import subprocess,sys

def test_long_numeric_regions_stay_within_candidate_budget():
 code="""
from app.services.source_candidates import candidates
text='Experience 1 year'+' '*100000+'QuantumTool'
assert candidates(text)==[]
text='Experience QuantumTool'+' '*100000+'1 year'
items=candidates(text)
assert [text[item.start:item.end] for item in items]==['QuantumTool']
"""
 subprocess.run([sys.executable,'-B','-c',code],check=True,capture_output=True,text=True,timeout=5)
