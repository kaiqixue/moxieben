"""Restore only this writing recheck feature; default checks, --apply backs up first."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import rollback_practice_fast as rollback
if __name__=='__main__':
    rollback.PRE='codex/practice-writing-recheck-pre-20261204'
    rollback.VERIFIED='codex/practice-writing-recheck-verified-20261204'
    rollback.FILES=('writing_grading.py','practice_workspace.py','static/practice.js')
    rollback.main()
