"""Patch only the caption locator of the external Desktop worker, preserving link checks."""
import shutil
from pathlib import Path


def install(root):
    worker=root/'worker.py'
    source=worker.read_text()
    start=source.index("        stage('find_caption')\n")+len("        stage('find_caption')\n")
    end=source.index('        # Caption belongs to a video card;',start)
    check="if copied != f'https://t.me/{channel}/{post}':"
    if check not in source[end:] or 'raise ValueError(\'post_link_mismatch\')' not in source[end:]:
        raise ValueError('missing link check')
    block=('        from desktop_caption import find_caption\n'
           '        point = find_caption(folder, caption, screen, locate, time.sleep)\n')
    if source[start:end]!=block and 'caption_not_visible' not in source[start:end]:
        raise ValueError('unexpected worker version')
    changed=source[:start]+block+source[end:]
    compile(changed,str(worker),'exec')
    helper=Path(__file__).with_name('desktop_caption.py')
    compile(helper.read_text(),str(helper),'exec')
    backup=root/'worker.py.before-caption-8454'
    if not backup.exists():
        shutil.copy2(worker,backup)
    tmp=root/'desktop_caption.py.tmp'
    shutil.copyfile(helper,tmp)
    tmp.chmod(0o644)
    tmp.replace(root/'desktop_caption.py')
    if changed!=source:
        tmp=root/'worker.py.tmp'
        tmp.write_text(changed)
        shutil.copymode(worker,tmp)
        tmp.replace(worker)


if __name__=='__main__':
    install(Path('/opt/bubus-desktop-worker'))
