"""The bridge without a pool and the organize plan's checks, never a model request.

The bridge always runs with --pool-root; pool dispatch and retry are covered in test_agent_dispatch.py,
the turns of a session in test_agent_session.py."""
from pathlib import Path
import tempfile
import unittest

import ecarsi.agent as bridge


class DurableBridgeTest(unittest.TestCase):
    def test_sample_validation_needs_no_science_packages(self):
        import subprocess
        import sys
        subprocess.run([sys.executable, "-c", '''
import sys
class NoScience:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'numpy', 'pandas', 'anndata', 'scanpy'}:
            raise AssertionError('Control validation imported ' + fullname)
sys.meta_path.insert(0, NoScience())
from ecarsi.plan import validate_sample_mapping
profile = {'name': 'source', 'obs_columns': {'sample': {'n_unique': 2, 'n_na': 0}}}
plan = {'sample_mapping': {'source': {'sample_column': 'sample', 'rationale': 'library IDs'}}}
validate_sample_mapping(plan, [profile])
profile['obs_columns']['sample']['n_na'] = 1
try:
    validate_sample_mapping(plan, [profile])
except ValueError as exc:
    assert 'leaves 1 cells NA' in str(exc)
else:
    raise AssertionError('Incomplete partition was accepted')
'''], check=True)

    def test_serve_requires_a_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = Path(tmp) / 'models.json'
            bridge.save(catalog, {'models': []})
            root = bridge.init(Path(tmp) / 'bridge', catalog)
            with self.assertRaisesRegex(ValueError, 'pool_root'):
                bridge.serve(root, once=True)


if __name__ == '__main__':
    unittest.main()
