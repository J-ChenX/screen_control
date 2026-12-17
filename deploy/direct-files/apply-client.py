"""将构建好的桥接客户端接到双栏文件页及复用双栏的桌面弹窗。"""
import re
import shutil
import sys
from pathlib import Path

client, portal = map(Path, sys.argv[1:])
pattern = re.compile(r'(<script type="module" crossorigin src=")/assets/([^"]+\.js)(")')
match = pattern.search((client / 'index.html').read_text())
if not match:
    raise SystemExit('构建目录缺少桥接客户端')
asset = match.group(2)
shutil.copy2(client / 'assets' / asset, portal / 'assets' / asset)
for page in (portal / 'devices').glob('*/*'):
    if page.name in ('files', 'desktop'):
        html = page.read_text()
        updated, count = pattern.subn(lambda m: m[1] + '/assets/' + asset + m[3], html)
        if count > 1 or (page.name == 'files' and count != 1):
            raise SystemExit('文件客户端入口不匹配 ' + str(page))
        if updated != html:
            page.write_text(updated)
