import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_local_installer as installer


class InstallerEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.bundle = self.root / 'Candidate.app'
        self.bundle.mkdir()

    def test_inventory_records_bytes_executable_bit_and_link_target(self):
        target = self.bundle / 'fixture'
        target.write_bytes(b'fixture')
        target.chmod(0o644)
        (self.bundle / 'alias').symlink_to('fixture')
        baseline = installer.inventory(self.bundle)
        self.assertEqual(baseline[Path('alias')], ('link', 'fixture'))
        target.chmod(0o744)
        changed = installer.inventory(self.bundle)
        self.assertEqual(baseline[Path('fixture')][:-1], changed[Path('fixture')][:-1])
        self.assertFalse(baseline[Path('fixture')][-1])
        self.assertTrue(changed[Path('fixture')][-1])
        target.write_bytes(b'different')
        self.assertNotEqual(changed[Path('fixture')][1], installer.inventory(self.bundle)[Path('fixture')][1])

    def test_inventory_rejects_symlink_as_bundle_root(self):
        (self.bundle / 'fixture').touch()
        alias = self.root / 'Alias.app'
        alias.symlink_to(self.bundle.name, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Expected a real application directory'):
            installer.inventory(alias)

    def test_inventory_rejects_links_outside_bundle(self):
        outside = self.root / 'fixture'
        outside.touch()
        (self.bundle / 'alias').symlink_to('../fixture')
        with self.assertRaisesRegex(ValueError, 'Link escapes bundle'):
            installer.inventory(self.bundle)

    def test_unexpected_install_metadata_stops_before_payload_checks(self):
        expanded = self.root / 'expanded'
        expanded.mkdir()
        for tag, location, children in (
            ('unexpected', '/Applications', ''),
            ('pkg-info', '/', ''),
            ('pkg-info', '/Applications', '<extra><scripts/></extra>'),
            ('pkg-info', '/Applications', '<relocate><bundle/></relocate>'),
        ):
            with self.subTest(tag=tag, location=location, children=children):
                (expanded / 'PackageInfo').write_text(
                    f'<{tag} identifier="local.musicworkbench.candidate" version="0.3.5" '
                    f'install-location="{location}" relocatable="false" postinstall-action="none">'
                    f'{children}</{tag}>', encoding='utf-8')
                with patch.object(installer, 'run', side_effect=['Bom\nPackageInfo\nPayload\n', '']) as run:
                    with self.assertRaisesRegex(ValueError, 'fixed, scriptless install'):
                        installer.verify_payload(self.root / 'fixture.pkg', expanded, self.bundle.name, '0.3.5', {})
                    self.assertEqual(run.call_count, 2)

    def test_verify_checks_both_digests_before_extracting(self):
        archive = self.root / 'fixture.zip'
        package = self.root / 'fixture.pkg'
        archive.write_bytes(b'fixture ZIP')
        package.write_bytes(b'fixture PKG')
        for zip_digest, pkg_digest, bad_artifact in (
            ('0' * 64, installer.sha(package), archive.name),
            (installer.sha(archive), '0' * 64, package.name),
        ):
            with self.subTest(bad_artifact=bad_artifact), patch.object(installer, 'run') as run:
                with self.assertRaisesRegex(ValueError, f'SHA-256 mismatch: {bad_artifact}'):
                    installer.verify_existing(archive, zip_digest, package, pkg_digest)
                run.assert_not_called()
