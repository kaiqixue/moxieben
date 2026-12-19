"""Only restore the null-coordinate compatibility change; no database rollback."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import rollback_practice_fast as rollback
if __name__=='__main__':
    rollback.PRE='codex/practice-live-acceptance-pre-20261204'
    rollback.VERIFIED='codex/practice-live-acceptance-verified-20261204'
    rollback.FILES=('writing_grading.py',)
    rollback.main()
