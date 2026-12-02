#!/usr/bin/env python3
"""Check Dotline's tab bar in isolated Yazi PTYs using settled terminal screens."""
import argparse
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

PLUGIN = Path(__file__).resolve().parent
FIXTURE = PLUGIN / 'tests/fixtures/config'
QUERY = ['config', 'get', 'yazi.settings.tab_bar', '--json']
DEFAULTS = dict(hide_in_tmux=True, only_with_multiple_tabs=True, labels='auto', width=20)
PROBE = '''--- @sync entry
return { entry = function()
  local value = { count = #cx.tabs, active = cx.tabs.idx,
    tmux = (os.getenv("TMUX") or "") ~= "", cwd = tostring(cx.active.current.cwd),
    theme = (require("dots.theme").snapshot or {}).id or "" }
  local f = assert(io.open(os.getenv("HOME") .. "/probe.json", "w"))
  f:write(require("dots.json").encode(value))
  f:close()
end }
'''


def response(options):
    return json.dumps(dict(schema=1, key=QUERY[2], value=options))


def wait_for(read, matches, description):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        value = read()
        if matches(value):
            return value
        time.sleep(.08)
    raise AssertionError(f'{description}\nLast observation: {value!r}')


class Session:
    def __init__(self, root, env):
        self.root = root
        self.env = env
        self.tmux = ['tmux', '-S', str(root / 'tmux.sock'), '-f', os.devnull]

    def run(self, *args, check=True):
        return subprocess.run([*self.tmux, *args], cwd=self.root, env=self.env, text=True,
                              capture_output=True, check=check, timeout=5)

    def key(self, key):
        self.run('send-keys', '-t', 'fixture:0.0', key)

    def screen(self, styled=False):
        flags = ['-e'] if styled else []
        return self.run('capture-pane', '-p', *flags, '-t', 'fixture:0.0').stdout.splitlines()

    def expect(self, labels=None):
        # The pane border touches the top row when the header releases its cell.
        border_row = 0 if labels is None else 1
        def matches(rows):
            if len(rows) <= border_row or not rows[border_row].startswith(('┌─', '╭─')):
                return False
            return labels is None or ' '.join(rows[0].split()) == labels
        return wait_for(self.screen, matches, f'Expected header {labels!r}; border on row {border_row + 1}')

    def state(self, count, active, in_tmux):
        path = self.root / 'home/probe.json'
        path.unlink(missing_ok=True)
        self.key('F12')
        def read():
            try:
                return json.loads(path.read_text())
            except (FileNotFoundError, json.JSONDecodeError):
                return None
        value = wait_for(read, bool, 'Yazi did not answer the tab probe')
        assert (value['count'], value['active'], value['tmux']) == (count, active, in_tmux), value
        return value

    def resize(self, width):
        self.run('resize-window', '-t', 'fixture:0', '-x', str(width), '-y', '28')

    def queries(self):
        path = self.root / 'calls.jsonl'
        return [json.loads(row) for row in path.read_text().splitlines()] if path.exists() else []

    def expect_queries(self, enabled):
        expected = [QUERY] if enabled else []
        wait_for(self.queries, lambda calls: calls == expected, 'Unexpected startup configuration calls')


@contextmanager
def session(config, *, in_tmux, managed, reply=None, runtime=PLUGIN, force_lookup=False, git_header=False):
    with tempfile.TemporaryDirectory(prefix='dots-tab-bar-') as temp:
        root = Path(temp)
        for name in ('home', 'config', 'cache', 'state', 'data', 'runtime', 'tmp', 'bin'):
            (root / name).mkdir(mode=0o700)
        src = root / 'work/alpha/src'
        other = root / 'work/beta/src'
        docs = root / 'work/docs'
        for folder in (src, other, docs):
            folder.mkdir(parents=True)
            (folder / 'sample.txt').touch()

        cfg = root / 'config/yazi'
        package = cfg / 'plugins/dots.yazi'
        package.mkdir(parents=True)
        for module in runtime.glob('*.lua'):
            if not module.name.startswith('test'):
                shutil.copyfile(module, package / module.name)
        for name in ('init.lua', 'keymap.toml', 'yazi.toml'):
            shutil.copyfile(config / name, cfg / name)
        if force_lookup and not managed:
            # The standalone example sets options locally. Opt this fixture in explicitly.
            init = cfg / 'init.lua'
            source = init.read_text()
            needle = 'dotline = {'
            # Insert into the main setup table, never the theme callback's nested overlay.
            at = source.index('\n  ' + needle) + len('\n  ' + needle)
            opt_at = source.index('tab_bar = {', at) + len('tab_bar = {')
            init.write_text(source[:opt_at] + '\n      from_dots_config = true,' + source[opt_at:])
        probe = cfg / 'plugins/tab-probe.yazi'
        probe.mkdir()
        (probe / 'main.lua').write_text(PROBE)
        actions = {
            'F1': 'tab_create --current', 'F2': f"cd '{other}'", 'F3': f"tab_create '{docs}'",
            'F4': 'tab_rename review', 'F5': 'tab_swap -1', 'F6': 'close',
            'F7': 'tab_switch 0', 'F8': f"cd '{docs}'", 'F9': 'plugin dots -- theme-refresh',
            'F10': 'tab_rename ' + '界' * 14, 'F11': 'quit', 'F12': 'plugin tab-probe',
        }
        with (cfg / 'keymap.toml').open('a') as keymap:
            for key, action in actions.items():
                keymap.write(f'\n[[mgr.prepend_keymap]]\non="<{key}>"\nrun={json.dumps(action)}\n')

        # Every Dots invocation is contained in the fixture, including error cases.
        fake = root / 'bin/dots'
        fake.write_text(f'#!{sys.executable}\n'
                        'import json, os, sys\n'
                        'from pathlib import Path\n'
                        'base = Path(os.environ["HOME"]).parent\n'
                        'with (base / "calls.jsonl").open("a") as calls:\n'
                        '    print(json.dumps(sys.argv[1:]), file=calls)\n'
                        'print((base / "reply.json").read_text())\n')
        fake.chmod(0o700)
        git_it = root / 'bin/git-it'
        git_it.write_text(f'#!{sys.executable}\nprint(\'{{"icon":"G","owned":false}}\')\n')
        git_it.chmod(0o700)
        (root / 'reply.json').write_text(response(DEFAULTS) if reply is None else reply)
        env = {k: v for k, v in os.environ.items() if k in ('PATH', 'PREFIX', 'LD_PRELOAD', 'TERMUX_VERSION')}
        env.update(HOME=str(root / 'home'), YAZI_CONFIG_HOME=str(cfg), XDG_CONFIG_HOME=str(cfg.parent),
                   XDG_CACHE_HOME=str(root / 'cache'), XDG_DATA_HOME=str(root / 'data'),
                   XDG_RUNTIME_DIR=str(root / 'runtime'), XDG_STATE_HOME=str(root / 'state'),
                   TMPDIR=str(root / 'tmp'), PATH=str(root / 'bin') + os.pathsep + env['PATH'],
                   GIT_CEILING_DIRECTORIES=str(root), GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TERMINAL_PROMPT='0', TERM='xterm-256color', LANG='C.UTF-8', YAZI_LOG='debug')
        if git_header:
            repo = root / 'work'
            for args in (['init', '-b', 'bar-header-fixture'],
                         ['-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                          'commit', '--allow-empty', '-m', 'Fixture']):
                subprocess.run(['git', *args], cwd=repo, env=env, capture_output=True, check=True, timeout=5)
        s = Session(root, env)
        launch = ['yazi', str(src)]
        if not in_tmux:
            # tmux provides only the terminal emulator for this case.
            launch = ['env', '-u', 'TMUX', '-u', 'TMUX_PANE', *launch]
        try:
            s.run('new-session', '-d', '-s', 'fixture', '-x', '120', '-y', '28', *launch)
            yield s
        finally:
            if s.run('has-session', '-t', 'fixture', check=False).returncode == 0:
                s.key('F11')
                deadline = time.monotonic() + 2
                while s.run('has-session', '-t', 'fixture', check=False).returncode == 0 and time.monotonic() < deadline:
                    time.sleep(.08)
            s.run('kill-server', check=False)


def refresh(s):
    # Use the same valid theme document as the standalone native theme suite.
    spec = importlib.util.spec_from_file_location('theme_fixture', PLUGIN / 'test-theme-native.py')
    theme = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(theme)
    state = s.root / 'state/dots/themes'
    version = state / 'generations/g.tabbar'
    version.mkdir(parents=True)
    (version / 'colors.json').write_text(json.dumps(theme.document(False)))
    (state / 'current').write_text('g.tabbar\n')
    s.key('F9')


def transitions(config, managed):
    with session(config, in_tmux=False, managed=managed) as s:
        s.expect()
        s.state(1, 1, False)
        s.key('F1')
        s.expect('1 2')
        s.state(2, 2, False)
        selected = s.screen(styled=True)[0]
        s.key('F7')
        s.state(2, 1, False)
        wait_for(lambda: s.screen(styled=True)[0], lambda row: row != selected, 'Selected tab style did not move')
        s.expect('1 2')
        s.key('F2')
        s.expect('1 beta/src 2 alpha/src')
        s.key('F4')
        s.expect('1 review 2 src')
        s.key('F8')
        s.expect('1 review 2 src')
        assert s.state(2, 1, False)['cwd'] == str(s.root / 'work/docs')
        s.key('F10')
        top = wait_for(lambda: s.screen()[0].split(), lambda words: len(words) == 4 and
                       words[0] == '1' and words[1].startswith('界') and words[2:] == ['2', 'src'],
                       'Wide manual name and second tab should both fit')
        cells = sum(2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1 for c in top[1])
        assert 16 <= cells <= DEFAULTS['width'] - 2 and top[1] != '界' * 14, top
        s.key('F6')
        s.expect()
        s.key('F1')
        s.expect('1 2')
        s.key('F3')
        s.expect('1 src 2 src 3 docs')
        s.key('F5')
        for width in (40, 80, 120):
            s.resize(width)
            s.expect('1 src 2 docs 3 src')
        s.state(3, 2, False)
        refresh(s)
        wait_for(lambda: s.state(3, 2, False)['theme'], lambda theme: theme == 'test-dark', 'Theme refresh')
        s.expect('1 src 2 docs 3 src')
        s.key('F6')
        s.expect('1 2')
        s.key('F6')
        s.expect()
        s.state(1, 1, False)
        s.expect_queries(managed)
    print('PASS TMUX-cleared Yazi PTY: row reclamation, tab labels, custom name, switching, '
          'reordering, 40/80/120 columns and closure', flush=True)


def settings(config, managed):
    with session(config, in_tmux=True, managed=managed) as s:
        s.expect()
        s.key('F1')
        s.state(2, 2, True)
        for width in (40, 80, 120):
            s.resize(width)
            s.expect()
        s.expect_queries(managed)
    options = dict(hide_in_tmux=False, only_with_multiple_tabs=False, labels='number', width=12)
    with session(config, in_tmux=True, managed=managed, force_lookup=True, reply=response(options)) as s:
        s.expect('1')
        s.key('F3')
        s.expect('1 2')
        (s.root / 'reply.json').write_text(response(DEFAULTS))
        refresh(s)
        s.resize(80)
        s.expect('1 2')
        wait_for(lambda: s.state(2, 2, True)['theme'], lambda theme: theme == 'test-dark', 'Theme refresh')
        s.expect_queries(True)
    with session(config, in_tmux=False, managed=managed, force_lookup=True, reply='{bad json') as s:
        s.expect()
        s.key('F3')
        s.expect('1 src 2 docs')
        s.expect_queries(True)
    print('PASS private tmux visibility, startup configuration overrides, malformed response fallback '
          'and query counts', flush=True)


def git_header(config, managed):
    with session(config, in_tmux=False, managed=managed, git_header=True) as s:
        s.expect()
        s.key('F1')
        def both_sides(rows):
            return (len(rows) > 2 and ' '.join(rows[0][:60].split()) == '1 2'
                    and 'work' in rows[0][60:] and 'bar-header-fixture' in rows[0][60:]
                    and rows[1].startswith(('┌─', '╭─')) and rows[-1].lstrip().startswith('N'))
        wait_for(s.screen, both_sides, 'Two-tab header should show tabs, repository and branch above the panes')
        s.key('F6')
        rows = s.expect()
        assert 'bar-header-fixture' not in rows[0] and rows[-1].lstrip().startswith('N'), rows
        s.state(1, 1, False)
        s.expect_queries(managed)
    print('PASS two-tab Git header and bottom status on full terminal screens', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config-dir', type=Path, help='Test a Dots-managed init.lua with startup lookup enabled')
    parser.add_argument('--pinned-plugin-dir', type=Path,
                        help='Additionally smoke-test the managed init with an older package runtime')
    args = parser.parse_args()
    if args.pinned_plugin_dir and not args.config_dir:
        parser.error('--pinned-plugin-dir needs a managed --config-dir')
    for tool in ('tmux', 'yazi', 'git'):
        if not shutil.which(tool):
            raise SystemExit('Required native tool unavailable: ' + tool)
    managed = args.config_dir is not None
    config = (args.config_dir or FIXTURE).resolve()
    transitions(config, managed)
    settings(config, managed)
    git_header(config, managed)
    if args.pinned_plugin_dir:
        with session(config, in_tmux=False, managed=True, runtime=args.pinned_plugin_dir.resolve()) as s:
            s.expect('1')
            s.key('F3')
            s.expect('1 2')
            s.state(2, 2, False)
            s.expect_queries(False)
        print('PASS pinned package starts with managed init and retains its original tab bar', flush=True)


if __name__ == '__main__':
    main()
