"""Guard Market/standalone compatibility at the distributed-file boundary."""
import json
from pathlib import Path
import re
import unittest
import subprocess
import tempfile
import shutil

ROOT = Path(__file__).resolve().parents[1]


class DistributionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('bash'), 'Bash installer')
    def test_full_installer_never_overwrites_market(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / 'plugins/accounts-limits'
            package.mkdir(parents=True)
            (package / '.hermes-catalog.json').write_text('{}')
            for opts in ([], ['--desktop-only']):
                result = subprocess.run(['bash', str(ROOT / 'install.sh'), '--hermes-home', tmp,
                                         '--skip-enable', *opts], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Market', result.stderr)
                self.assertFalse((Path(tmp) / 'desktop-plugins').exists())
                self.assertFalse((package / 'plugin_init.py').exists())

    def test_release_versions(self):
        def version(folder):
            value = (folder / 'plugin.yaml').read_text(encoding='utf-8')
            match = re.search(r'^version: (.+)$', value, re.M)
            assert match is not None, 'Missing package version'
            return match[1]

        release = version(ROOT)
        for folder in (ROOT, ROOT / 'catalog'):
            self.assertEqual(version(folder), release)
            manifest = json.loads((folder / 'dashboard/manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['version'], release)
        for file in ('dashboard/account_controls_runtime.py', 'catalog/dashboard/plugin_api.py', 'build-windows.py'):
            self.assertIn(f"VERSION = '{release}'", (ROOT / file).read_text(encoding='utf-8').replace(': str =', ' ='))

    def test_shared_analytics_engine(self):
        # Catalog bundles a public runtime shim; never symlink outside its reviewed subtree.
        def engine(folder):
            text = (folder / 'dashboard/usage_analytics.py').read_text(encoding='utf-8')
            return text[text.index('def analytics_config_path('):].strip()

        self.assertEqual(engine(ROOT / 'catalog'), engine(ROOT),
                         'Keep the engine identical after the runtime-specific prelude.')
