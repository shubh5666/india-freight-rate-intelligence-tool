import json
import tempfile
import unittest
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import requests

import collect


class CollectorFailureTests(unittest.TestCase):
    def test_safe_database_code_never_returns_raw_secret_bearing_error(self):
        secret_url = 'postgresql://user:do-not-print@db.example.invalid/postgres'
        error = RuntimeError(f'connection failed for {secret_url}')
        self.assertEqual(collect.safe_sqlstate(error), 'UNCLASSIFIED')
        self.assertNotIn('do-not-print', collect.safe_sqlstate(error))

    def test_database_writer_disables_prepared_statements(self):
        connection = MagicMock()
        psycopg = SimpleNamespace(connect=Mock(return_value=connection))
        transaction_url = 'postgresql://example.invalid/postgres?pgbouncer=true'

        with (
            patch.dict(os.environ, {'DIRECT_URL': '', 'DATABASE_URL': transaction_url}),
            patch.dict(sys.modules, {'psycopg': psycopg}),
        ):
            collect.store_database([], [])

        psycopg.connect.assert_called_once_with('postgresql://example.invalid/postgres', prepare_threshold=None)

    def test_database_writer_batches_rows_and_preserves_idempotent_provenance(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = connection.cursor.return_value.__enter__.return_value
        psycopg = SimpleNamespace(connect=Mock(return_value=connection))
        report = {
            'id': 'report-1', 'source': 'Shriram Finance', 'url': 'https://example.invalid/report.pdf',
            'checksum': 'a' * 64, 'collectedAt': '2026-12-24T04:09:20+00:00',
            'issue': '2026-11', 'publishedAt': None,
            'observations': [
                {'metric': 'freight', 'geography': f'Lane-{i}', 'period': '2026-11', 'value': i,
                 'unit': 'INR', 'kind': 'reported', 'page': 2, 'raw': f'row {i}', 'sampleCount': None}
                for i in range(501)
            ],
        }
        statuses = [
            {'source': 'Shriram Finance', 'checkedAt': '2026-12-24T04:09:29+00:00', 'ok': True, 'message': 'ok'},
            {'source': 'PPAC', 'checkedAt': '2026-12-24T04:09:54+00:00', 'ok': True, 'message': 'ok'},
        ]

        with (
            patch.dict(os.environ, {'DIRECT_URL': 'postgresql://example.invalid/postgres'}),
            patch.dict(sys.modules, {'psycopg': psycopg}),
        ):
            collect.store_database([report], statuses)

        calls = cursor.execute.call_args_list
        self.assertEqual(len(calls), 4)  # one report, two observation batches, one status batch
        self.assertEqual(calls[0].args[1][:7], ['report-1', 'Shriram Finance', report['url'], 'a' * 64,
                                                report['collectedAt'], '2026-11', None])
        self.assertIn('ON CONFLICT (id) DO NOTHING', calls[0].args[0])
        first_observation_batch = calls[1].args[1]
        second_observation_batch = calls[2].args[1]
        self.assertEqual(len(first_observation_batch), 500 * 11)
        self.assertEqual(len(second_observation_batch), 11)
        expected_id = collect.sha256(b'report-1|freight|Lane-0|2026-11').hexdigest()[:32]
        self.assertEqual(first_observation_batch[:11],
                         [expected_id, 'report-1', 'freight', 'Lane-0', '2026-11', 0,
                          'INR', 'reported', 2, 'row 0', None])
        self.assertIn('ON CONFLICT (id) DO NOTHING', calls[1].args[0])
        self.assertIn('row 500', second_observation_batch)
        self.assertEqual(calls[3].args[1], ['Shriram Finance', statuses[0]['checkedAt'], True, 'ok',
                                           'PPAC', statuses[1]['checkedAt'], True, 'ok'])

    def test_snapshot_row_verification_counts_reports_observations_and_statuses(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (7, 14646, 2)
        psycopg = SimpleNamespace(connect=Mock(return_value=connection))

        with (
            patch.dict(os.environ, {'DIRECT_URL': 'postgresql://example.invalid/postgres'}),
            patch.dict(sys.modules, {'psycopg': psycopg}),
        ):
            result = collect.verify_snapshot_rows(['r1', 'r2'], ['PPAC', 'Shriram Finance'])

        self.assertEqual(result, {'reports': 7, 'observations': 14646, 'source_statuses': 2})
        query, parameters = cursor.execute.call_args.args
        self.assertIn('COUNT(*) FROM "Report"', query)
        self.assertIn('COUNT(*) FROM "Observation"', query)
        self.assertIn('COUNT(*) FROM "SourceStatus"', query)
        self.assertEqual(parameters, ['r1', 'r2', 'r1', 'r2', 'PPAC', 'Shriram Finance'])

    def test_snapshot_import_is_idempotent_path_and_does_not_fetch_sources(self):
        snapshot = {
            'reports': [
                {'id': 'shriram-1', 'source': 'Shriram Finance', 'url': 'https://example.invalid/a.pdf',
                 'checksum': 'a' * 64, 'collectedAt': '2026-12-24T04:09:20+00:00',
                 'observations': [{'metric': 'freight', 'geography': 'A-B-A', 'period': '2026-11',
                                   'value': 1, 'unit': 'INR', 'kind': 'reported', 'raw': '1'}]},
                {'id': 'ppac-1', 'source': 'PPAC', 'url': 'https://example.invalid/b.pdf',
                 'checksum': 'b' * 64, 'collectedAt': '2026-12-24T04:09:54+00:00',
                 'observations': [{'metric': 'diesel', 'geography': 'Delhi', 'period': '2026-12-23',
                                   'value': 1, 'unit': 'INR / litre', 'kind': 'reported', 'raw': '1'}]},
            ],
            'statuses': [
                {'source': 'Shriram Finance', 'checkedAt': '2026-12-24T04:09:29+00:00', 'ok': True, 'message': 'ok'},
                {'source': 'PPAC', 'checkedAt': '2026-12-24T04:09:54+00:00', 'ok': True, 'message': 'ok'},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'snapshot.json'
            path.write_text(json.dumps(snapshot), encoding='utf8')
            with (
                patch.object(collect, 'store_database') as store_database,
                patch.object(collect, 'fetch', side_effect=AssertionError('snapshot import must not fetch')),
                patch.object(collect, 'verify_snapshot_rows', return_value={
                    'reports': 2, 'observations': 2, 'source_statuses': 2,
                }) as verify_rows,
            ):
                result = collect.import_snapshot(path)

        self.assertEqual(result['reports'], 2)
        self.assertEqual(result['observations'], 2)
        self.assertFalse(result['source_fetch_performed'])
        self.assertTrue(result['database_verified'])
        store_database.assert_called_once_with(snapshot['reports'], snapshot['statuses'])
        verify_rows.assert_called_once_with(['shriram-1', 'ppac-1'], ['PPAC', 'Shriram Finance'])

    def test_snapshot_import_rejects_failed_source_before_database_write(self):
        snapshot = {
            'reports': [
                {'id': 'shriram-1', 'source': 'Shriram Finance', 'url': 'x', 'checksum': 'a',
                 'collectedAt': '2026-12-24T04:09:20+00:00',
                 'observations': [{'metric': 'freight', 'geography': 'A-B-A', 'period': '2026-11',
                                   'value': 1, 'unit': 'INR', 'kind': 'reported', 'raw': '1'}]},
                {'id': 'ppac-1', 'source': 'PPAC', 'url': 'x', 'checksum': 'b',
                 'collectedAt': '2026-12-24T04:09:54+00:00',
                 'observations': [{'metric': 'diesel', 'geography': 'Delhi', 'period': '2026-12-23',
                                   'value': 1, 'unit': 'INR / litre', 'kind': 'reported', 'raw': '1'}]},
            ],
            'statuses': [
                {'source': 'Shriram Finance', 'checkedAt': '2026-12-24T04:09:29+00:00', 'ok': True},
                {'source': 'PPAC', 'checkedAt': '2026-12-24T04:09:54+00:00', 'ok': False},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'snapshot.json'
            path.write_text(json.dumps(snapshot), encoding='utf8')
            with patch.object(collect, 'store_database') as store_database:
                with self.assertRaises(collect.SnapshotValidationError):
                    collect.import_snapshot(path)
        store_database.assert_not_called()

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
