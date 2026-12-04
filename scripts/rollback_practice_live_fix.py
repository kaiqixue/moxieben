"""Guarded rollback of this live-receipt fix only. Default checks; --apply restores."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import rollback_practice_fast as rollback

if __name__=='__main__':
    rollback.PRE='codex/practice-live-fix-pre-20261204'
    rollback.VERIFIED='codex/practice-live-fix-verified-20261204'
    rollback.FILES=('practice_prompt.py','practice_workspace.py','translation_grading.py','scoring_workflow.py','static/practice.js')
    print('Live-fix rollback target: '+rollback.PRE+' (ddc9dcb); no database or Git branch changes.')
    rollback.main()
