import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import requests

import collect


class CollectorFailureTests(unittest.TestCase):
    def test_no_db_success_writes_to_selected_output_directory(self):
        bulletin = 'https://cdn.shriramfinance.in/sfl-kalam/files/2026-12/mobility.pdf'
        ppac_pdf = 'https://ppac.gov.in/uploads/DailyPriceMSHSD_23.12.2026.pdf'

        def fake_fetch(url):
            if url == collect.ARCHIVE:
                return SimpleNamespace(text='archive')
            if url == collect.PPAC:
                return SimpleNamespace(text='<a href="/uploads/DailyPriceMSHSD_23.12.2026.pdf">PDF</a>')
            if url == ppac_pdf:
                return SimpleNamespace(content=b'%PDF-test')
            return SimpleNamespace(content=b'%PDF-test')

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'isolated-output'
            with (
                patch.object(collect, 'fetch', side_effect=fake_fetch),
                patch.object(collect, 'discover_bulletins', return_value=[bulletin]),
                patch.object(collect, 'pdf_pages', return_value=['Table Posted: 23-Dec-2026']),
                patch.object(collect, 'parse_bulletin', return_value=[{'metric': 'freight'}]),
                patch.object(collect, 'parse_diesel', return_value=[{'metric': 'diesel'}]),
                patch.object(collect.time, 'sleep'),
                patch.object(collect, 'store_database') as store_database,
            ):
                collect.run(1, write_db=False, output_dir=output)

            snapshot = (output / 'latest.json').read_text(encoding='utf8')
            self.assertIn('Shriram Finance', snapshot)
            self.assertIn('PPAC', snapshot)
            store_database.assert_not_called()

    def test_one_source_failure_preserves_snapshot_and_skips_database(self):
        bulletin = 'https://cdn.shriramfinance.in/sfl-kalam/files/2026-12/mobility.pdf'
        ppac_pdf = 'https://ppac.gov.in/uploads/DailyPriceMSHSD_23.12.2026.pdf'

        def fake_fetch(url):
            if url == collect.ARCHIVE:
                return SimpleNamespace(text='archive')
            if url == bulletin:
                raise requests.ConnectionError('simulated source failure')
            if url == collect.PPAC:
                return SimpleNamespace(text='<a href="/uploads/DailyPriceMSHSD_23.12.2026.pdf">PDF</a>')
            if url == ppac_pdf:
                return SimpleNamespace(content=b'%PDF-test')
            raise AssertionError(f'unexpected URL: {url}')

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'safe-output'
            output.mkdir()
            snapshot = output / 'latest.json'
            snapshot.write_text('{"previous":"complete snapshot"}', encoding='utf8')

            with (
                patch.object(collect, 'fetch', side_effect=fake_fetch),
                patch.object(collect, 'discover_bulletins', return_value=[bulletin]),
                patch.object(collect, 'pdf_pages', return_value=['Table Posted: 23-Dec-2026']),
                patch.object(collect, 'parse_diesel', return_value=[{'metric': 'diesel'}]),
                patch.object(collect.time, 'sleep'),
                patch.object(collect, 'store_database') as store_database,
            ):
                with self.assertRaises(SystemExit) as error:
                    collect.run(1, write_db=True, output_dir=output)

            self.assertEqual(error.exception.code, 1)
            self.assertEqual(snapshot.read_text(encoding='utf8'), '{"previous":"complete snapshot"}')
            store_database.assert_not_called()


if __name__ == '__main__':
    unittest.main()
