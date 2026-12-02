"""Install isolated, pinned YouTube tooling as botadmin, never system-wide."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import urllib.request

from youtube_media import ROOT

NODE='node-v24.23.0-linux-x64'
NODE_SHA256='2fc22187ff0f84142061112bb34fa8e1f5161172f0735b8aa98ba45917fa2369'


def install():
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','AMD64'):
        raise ValueError('This pinned runtime is for Linux x86_64')
    ROOT.mkdir(parents=True,exist_ok=True)
    subprocess.run([sys.executable,'-m','venv',str(ROOT/'venv')],check=True)
    subprocess.run([str(ROOT/'venv/bin/python'),'-m','pip','install','-r',
                    str(Path(__file__).with_name('requirements-youtube-monitor.txt'))],check=True)
    url='https://nodejs.org/dist/v24.23.0/'+NODE+'.tar.xz'
    with urllib.request.urlopen(url,timeout=90) as r:raw=r.read(60_000_001)
    if len(raw)>60_000_000 or hashlib.sha256(raw).hexdigest()!=NODE_SHA256:
        raise ValueError('Node archive checksum mismatch')
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:xz') as t:
        binary=t.extractfile(NODE+'/bin/node').read()
    folder=ROOT/'bin';folder.mkdir(exist_ok=True)
    temp=folder/'node.new';temp.write_bytes(binary);temp.chmod(0o755);temp.replace(folder/'node')
    (ROOT/'node-install.json').write_text(json.dumps(dict(url=url,sha256=NODE_SHA256)))


def check():
    subprocess.run([str(ROOT/'venv/bin/python'),'-m','yt_dlp','--version'],check=True)
    subprocess.run([str(ROOT/'bin/node'),'--version'],check=True)
    subprocess.run(['ffmpeg','-version'],check=True,stdout=subprocess.DEVNULL)
    subprocess.run(['ffprobe','-version'],check=True,stdout=subprocess.DEVNULL)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--install',action='store_true');args=p.parse_args()
    if args.install:install()
    check()
