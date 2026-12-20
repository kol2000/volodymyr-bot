"""Private backup additions and isolated recovery drill. Never start restored services."""
import hashlib
import json
import sqlite3
import tarfile
from contextlib import closing
from pathlib import Path

TREES=('football_live','football_expansion','football_forward','football_backtest',
       'football_v8_shadow','football_v8_europe_evaluation','football_v8_epl_shadow',
       'football_v8_laliga_shadow','football_v8_ligue1_shadow','football_v8_seriea_shadow',
       'album_exclusions.txt','health/incidents.json','panel-auth.json','audit','football_audit_owner.enabled')


def enrich(tar,root):
    for name in TREES:
        folder=root/'state'/name
        for p in (folder.rglob('*') if folder.is_dir() else [folder]):
            if not p.is_file() or p.is_symlink() or p.name.endswith(('.lock','.tmp','-wal','-shm','-journal','.db','.sqlite3','.sqlite')):
                continue
            if not p.resolve().is_relative_to((root/'state').resolve()):
                raise ValueError('outside state')
            tar.add(p,arcname=p.relative_to(root),recursive=False)
    units=Path('/etc/systemd/system')
    for prefix in ('bubus-','volodymyr-'):
        for pattern in ('*.timer','*.service','*.service.d/*.conf','*.timer.d/*.conf'):
            for p in units.glob(prefix+pattern):
                if p.is_file() and not p.is_symlink():
                    tar.add(p,arcname='systemd/'+str(p.relative_to(units)),recursive=False)


def drill(archive,dest):
    manifest=json.loads(archive.with_suffix('.json').read_text())
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=manifest['sha256']:
            raise ValueError('checksum')
    dest.mkdir(mode=0o700,exist_ok=False)
    with tarfile.open(archive) as tar:
        for entry in tar:
            if not (entry.isfile() or entry.isdir()):
                raise ValueError('unexpected member')
            tar.extract(entry,dest,filter='data')
    state=dest/'state'
    counts={}
    for path in state.rglob('*.sqlite3'):
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute('pragma integrity_check').fetchall()!=[('ok',)]:
                raise ValueError('integrity')
            counts[str(path.relative_to(dest))]={t:db.execute('SELECT count(*) FROM "'+t.replace('"','""')+'"').fetchone()[0]
                for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    from forecast_report_selection import select
    return dict(databases=counts, forecasts=len(select(state/'football_forecasts')),
                config=bool(json.loads((state/'config.json').read_text())),
                calendars=(state/'football_live/calendars').exists(),
                units=len(list((dest/'systemd').glob('*.service'))))


if __name__=='__main__':
    import sys
    print(json.dumps(drill(Path(sys.argv[1]),Path(sys.argv[2]))))
