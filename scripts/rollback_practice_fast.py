"""Restore only fast-translation runtime files, after an exact verified-version check.

Default is read-only. --apply backs up and restores three source files, never data,
the Git index, branches, or services. Restart the isolated trial service separately.
"""
import argparse,hashlib,json,subprocess
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PRE='codex/practice-pre-fast-20261204'
VERIFIED='codex/practice-fast-verified-20261204'
FILES=('practice_prompt.py','practice_workspace.py','static/practice.js')
def blob(ref,path):
    return subprocess.check_output(['git','show',ref+':'+path],cwd=ROOT)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--apply',action='store_true');a=p.parse_args()
    before={f:(ROOT/f).read_bytes() for f in FILES}
    old={f:blob(PRE,f) for f in FILES};new={f:blob(VERIFIED,f) for f in FILES}
    if all(before[f]==old[f] for f in FILES):
        print('Already at pre-fast source; no change.');return
    changed=[f for f in FILES if before[f]!=new[f]]
    if changed:raise SystemExit('Refusing to overwrite later/unrelated edits: '+', '.join(changed))
    if not a.apply:
        print('Verified rollback available for: '+', '.join(FILES))
        print('Use --apply only when rolling back; it does not restart the service.');return
    backup=(ROOT/'outputs/practice-fast-rollback'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
    if not backup.is_relative_to(ROOT.resolve()):raise SystemExit('Backup outside workspace')
    backup.mkdir(parents=True,exist_ok=False)
    for f,data in before.items():
        path=backup/f;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
    (backup/'manifest.json').write_text(json.dumps({f:hashlib.sha256(data).hexdigest() for f,data in before.items()},indent=2))
    written=[]
    try:
        for f in FILES:
            if (ROOT/f).read_bytes()!=before[f]:raise RuntimeError('Source changed during rollback: '+f)
            (ROOT/f).write_bytes(old[f]);written.append(f)
        assert all((ROOT/f).read_bytes()==old[f] for f in FILES)
    except Exception:
        for f in written:(ROOT/f).write_bytes(before[f])
        raise
    print('Restored pre-fast source only. Backup: '+str(backup))
    print('Restart the isolated 5045 trial service to load restored Python code.')

if __name__=='__main__':main()
