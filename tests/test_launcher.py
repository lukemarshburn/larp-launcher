"""The launcher: the command line and environment it starts Larp with, matched against Larp's own launch.ps1."""
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from larplauncher import config, launcher as LA  # noqa: E402

FIX = Path(__file__).resolve().parent / 'fixtures'


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ['LOCALAPPDATA'] = str(self.tmp / 'appdata')
        self.larp = self.tmp / 'Larp'
        (self.larp / 'bin').mkdir(parents=True)
        shutil.copy(FIX / 'launch-v1.2.2.ps1', self.larp / 'bin' / 'launch.ps1')
        self.game = self.tmp / 'GTA6'
        self.game.mkdir()
        (self.game / LA.GAME_EXE).write_bytes(b'MZ')
        # a stand-in larp.exe: records its arguments and LARP_ environment, then exits with code 7
        exe = self.larp / 'bin' / 'larp.exe'
        exe.write_text('#!%s\nimport json, os, sys\nopen(os.path.join(os.getcwd(), "ran.json"), "w").write(json.dumps('
                       '{"argv": sys.argv[1:], "env": {k: v for k, v in os.environ.items() if k.startswith("LARP_")}}))\n'
                       'print("hello from larp")\nsys.exit(7)\n' % sys.executable)
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def game_settings(self, **kw):
        g = dict(config.DEFAULTS['game'])
        g.update(kw)
        return g

    def test_install_checks_and_configure(self):
        self.assertTrue(any('game-dir.txt' in p for p in LA.check_install(self.larp)))
        with self.assertRaises(LA.LaunchError):
            LA.set_game_dir(self.larp, self.tmp)                  # no game exe there
        LA.set_game_dir(self.larp, self.game)
        self.assertEqual(LA.check_install(self.larp), [])
        self.assertEqual(LA.game_dir(self.larp), self.game.resolve())

    def test_matches_launch_ps1_by_default(self):
        LA.set_game_dir(self.larp, self.game)
        cmd, env, cwd, log = LA.build(self.larp, self.game_settings(), base_env={'PATH': 'x', 'LARP_HDR': '1'})
        # launch.ps1: run "<title>" --execute -- -skipToIIS, Series X, stream budget default
        self.assertEqual(cmd[1:], ['run', str(self.game.resolve() / LA.GAME_EXE), '--execute', '--', '-skipToIIS'])
        self.assertTrue(cmd[0].endswith(os.path.join('bin', 'larp.exe')))
        self.assertEqual(env['LARP_FRAME_RATE'], '60')
        self.assertEqual(env['LARP_CACHE_DIR'], str(self.larp.resolve() / 'cache'))
        self.assertEqual(env['LARP_DATA_DIR'], str(self.larp.resolve() / 'data'))
        self.assertEqual(env['LARP_DLSS_PATH'], str(self.larp.resolve() / 'bin' / 'dlss'))
        # the literal switches of the installed launch.ps1, and nothing inherited (it clears LARP_*)
        for k, v in {'LARP_DS_TRIGGERS': '1', 'LARP_PROMPTS': 'auto', 'LARP_TRAINER': '1'}.items():
            self.assertEqual(env[k], v)
        self.assertNotIn('LARP_HDR', env)                         # commented out in launch.ps1, inherited one dropped
        self.assertNotIn('LARP_MFG_UNLOCKER', env)
        self.assertEqual(env['PATH'], 'x')

    def test_settings_and_options_ini(self):
        LA.set_game_dir(self.larp, self.game)
        (self.larp / 'options.ini').write_text('frame_rate = 40 ; my cap\nstream_budget = 2500\n')
        g = self.game_settings(console='series-s', intro=True, hdr='1', hdr_paper_white='200', display_mode='borderless',
                               prompts='playstation', extra_env='# comment\nLARP_MOUSE_SENS=1.5\n$env:LARP_WALK_KEY = \'G\'')
        cmd, env, _, _ = LA.build(self.larp, g, base_env={})
        self.assertIn('--console', cmd)
        self.assertEqual(cmd[cmd.index('--console') + 1], 'series-s')
        self.assertEqual(cmd[cmd.index('--stream-budget') + 1], '2500')
        self.assertEqual(cmd[-1], '--')                           # intro on: no -skipToIIS
        self.assertEqual(env['LARP_FRAME_RATE'], '40')
        self.assertEqual((env['LARP_HDR'], env['LARP_HDR_PAPER_WHITE'], env['LARP_DISPLAY_MODE']), ('1', '200', 'borderless'))
        self.assertEqual(env['LARP_PROMPTS'], 'playstation')     # the setting wins over launch.ps1's literal
        self.assertEqual((env['LARP_MOUSE_SENS'], env['LARP_WALK_KEY']), ('1.5', 'G'))
        cmd2, env2, _, _ = LA.build(self.larp, self.game_settings(frame_rate='30', stream_budget='4000'), base_env={})
        self.assertEqual(env2['LARP_FRAME_RATE'], '30')            # the launcher's value wins over options.ini
        self.assertEqual(cmd2[cmd2.index('--stream-budget') + 1], '4000')

    def test_bad_values_are_refused(self):
        LA.set_game_dir(self.larp, self.game)
        for bad in (dict(hdr_paper_white='9999'), dict(resolution='8k'), dict(frame_rate='fast'),
                    dict(extra_env='PATH=C:\\evil'), dict(extra_env='LARP_DATA_DIR=C:\\elsewhere'),
                    dict(extra_env='not a setting')):
            with self.assertRaises(LA.LaunchError, msg=bad):
                LA.build(self.larp, self.game_settings(**bad), base_env={})

    @unittest.skipIf(os.name == 'nt', 'the stand-in larp.exe is a script')
    def test_start_runs_and_logs(self):
        LA.set_game_dir(self.larp, self.game)
        p, used = LA.start(self.larp, self.game_settings(hdr='1'))
        self.assertEqual(p.wait(), 7)
        ran = json.loads((self.larp / 'ran.json').read_text())
        self.assertEqual(ran['argv'][:1], ['run'])
        self.assertEqual(ran['env']['LARP_HDR'], '1')
        self.assertIn('hello from larp', (self.larp / 'logs' / 'play.log').read_text())
        self.assertIn('hdr=1', used)

    def test_exit_hints_signed_and_unsigned(self):
        self.assertIn('0x887A0005', LA.exit_hint(-2005270523))
        self.assertIn('0x887A0005', LA.exit_hint(0x887A0005))
        self.assertEqual(LA.exit_hint(0), '')

    def test_testing_mode_is_the_default(self):
        self.assertTrue(config.load()['testing_mode'])
        config.save({'testing_mode': 'garbage'})
        self.assertTrue(config.load()['testing_mode'])
        c = config.load()
        c['testing_mode'] = False
        config.save(c)
        self.assertFalse(config.load()['testing_mode'])

    def test_cli_push_is_refused_in_testing_mode(self):
        from larplauncher import cli
        LA.set_game_dir(self.larp, self.game)
        self.assertEqual(cli.main(['push', '--larp', str(self.larp)]), 3)



class ConfigTests(unittest.TestCase):
    def test_pull_is_off_by_default_and_old_configs_are_switched_off(self):
        import json
        tmp = Path(tempfile.mkdtemp())
        os.environ['LOCALAPPDATA'] = str(tmp)
        from larplauncher import config
        self.assertFalse(config.load()['auto_pull'])
        (tmp / 'LarpLauncher').mkdir(parents=True, exist_ok=True)
        config.path().write_text(json.dumps({'auto_pull': True, 'testing_mode': True}))      # saved by v0.1/v0.2
        self.assertFalse(config.load()['auto_pull'])
        config.path().write_text(json.dumps({'auto_pull': True, 'config_version': 2}))       # chosen on purpose later
        self.assertTrue(config.load()['auto_pull'])
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == '__main__':
    unittest.main(verbosity=2)