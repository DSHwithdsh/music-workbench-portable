"""Exercise the native service wizard in an isolated PC emulator. No pairing or account required."""
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time


def check(target):
    if not re.fullmatch(r'127\.0\.0\.1:\d{1,5}', target):
        raise ValueError("use the loopback hdc address of an isolated test emulator")

    def hdc(*args):
        result = subprocess.run(['hdc', '-t', target, *args], capture_output=True, text=True, timeout=15)
        if result.returncode or '[Fail]' in result.stdout:
            raise RuntimeError('hdc operation failed')
        return result.stdout.strip()

    if not hdc('shell', 'param get const.product.software.version').startswith('emulator '):
        raise ValueError('test emulator required')
    api = int(hdc('shell', 'param get const.ohos.apiversion'))
    remote = '/data/local/tmp/mwb-wizard-' + secrets.token_hex(8) + '.json'

    def walk(tree):
        yield tree['attributes']
        for child in tree['children']:
            yield from walk(child)

    def screen():
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'view.json'
            try:
                hdc('shell', 'uitest dumpLayout -p ' + remote)
                hdc('file', 'recv', remote, str(path))
                return list(walk(json.loads(path.read_text(encoding='utf-8'))))
            finally:
                hdc('shell', 'rm -f ' + remote)

    def click(label):
        group = screen()
        match, = [a for a in group if a.get('text') == label and a.get('type') == 'Button']
        own = {a.get('text') for a in group if a.get('hostWindowId') == match.get('hostWindowId')}
        assert '音乐下载' in own and '下载与任务' in own and '本地转码' in own
        x1, y1, x2, y2 = map(int, re.findall(r'-?\d+', match['bounds']))
        hdc('shell', f'uitest uiInput click {(x1+x2)//2} {(y1+y2)//2}')
        time.sleep(.35)

    def expect(prefix, text='', command=''):
        for _ in range(4):
            nodes = screen()
            labels = [a.get('text', '') for a in nodes]
            if any(s.startswith(prefix) for s in labels) and (not text or text in labels):
                if command:
                    assert [a['text'] for a in nodes if a.get('id') == 'desktopCommand'] == [command]
                return nodes
            time.sleep(.25)
        raise AssertionError('missing wizard content ' + prefix)

    expect('本机服务设置', '选择连接文件')
    click('本机服务设置')
    setup = expect(f'系统 API {api}', '查看启动命令')
    assert any(a.get('text', '').startswith('以下步骤适用于') for a in setup) == (api < 26)
    click('查看启动命令')
    for button, prefix, suffix in [('在线清单', '准备工作台 HTTPS', ' --online'),
                                   ('我的音乐目录', '在解压目录中新建 Music', ' --share ./Music'),
                                   ('先试一首', '开发包自带 3 分', '')]:
        click(button)
        expect(prefix, '服务已启动', 'bash service/start.sh' + suffix)
    click('服务已启动')
    last = expect('检查连接并配对', '选择连接文件')
    assert not any(a.get('id') == 'pairInput' for a in last)
    click('粘贴连接文本')
    last = expect('读取并检查')
    assert any(a.get('id') == 'desktopPublicText' for a in last)
    assert not any(a.get('id') == 'pairInput' for a in last)
    click('上一步')
    expect('开发包自带 3 分')
    click('稍后设置')
    expect('本机服务设置', '选择连接文件')
    print(f'PASS API {api} wizard, storage, three matching commands and descriptions, back and skip')


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) != 2:
        sys.exit('With the download page open, run python3 -B desktop_setup.py EMULATOR_HDC_TARGET')
    check(sys.argv[1])
