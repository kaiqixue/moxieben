"""Default checks; --apply backs up and restores only the pre-batch runtime entry."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import rollback_practice_fast as rollback
if __name__=='__main__':
    rollback.PRE='codex/practice-batch-pre-20261204'
    rollback.VERIFIED='codex/practice-batch-verified-20261204'
    rollback.FILES=('practice_workspace.py','grading_jobs.py','static/practice.js','static/practice.css','templates/index.html')
    rollback.main()
