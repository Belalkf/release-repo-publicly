import json
from unittest.mock import patch

from history_fixture import HistoryFixture, module


class HistoryBatchTests(HistoryFixture):
    def test_many_objects_use_few_git_reads(self):
        for number in range(300):
            (self.root / f'file-{number}.txt').write_text(f'Example {number}')
        secret = 'gh' + 'p_' + 'X' * 40
        (self.root / 'removed.txt').write_text(secret)
        (self.root / 'empty.txt').touch()
        self.commit()
        (self.root / 'removed.txt').unlink()
        self.commit()
        self.git('tag', '-a', 'example', '-m', 'Example tag')
        with patch.object(module.subprocess, 'run', wraps=module.subprocess.run) as run:
            report = module.audit(self.root)
        reads = [call.args[0] for call in run.call_args_list if 'cat-file' in call.args[0]]
        self.assertEqual(len([args for args in reads if '--batch' in args]), 3)
        self.assertEqual(len(reads), 4)
        self.assertTrue(report['complete'])
        self.assertEqual(report['inspected_objects'], 305)
        self.assertEqual(report['commits'], 2)
        self.assertEqual(len(report['findings']), 1)
        self.assertNotIn(secret, json.dumps(report))

    def test_batches_keep_order_and_do_not_read_skipped_objects(self):
        values = {b'a': b'abc', b'b': b'', b'c': b'123456', b'd': b'xy', b'e': b'z'}
        selected = list(values)
        metadata = b''.join(oid + b' blob ' + str(len(data)).encode() + b'\n'
                            for oid, data in values.items())
        calls = []

        def run(arguments, data):
            self.assertEqual(arguments, ['cat-file', '--batch'])
            ids = data.splitlines()
            calls.append(ids)
            return b''.join(oid + b' blob ' + str(len(values[oid])).encode() + b'\n' + values[oid] + b'\n'
                            for oid in ids)

        with patch.object(module, 'BATCH_BYTES', 4), patch.object(module, 'BATCH_ITEMS', 2):
            rows = list(module.read_objects(run, selected, metadata, max_bytes=5, total_bytes=5))
        self.assertEqual(calls, [[b'a', b'b'], [b'd']])
        self.assertEqual(rows, [(b'a', b'blob', b'abc'), (b'b', b'blob', b''),
                                (b'c', b'blob', None), (b'd', b'blob', b'xy'), (b'e', b'blob', None)])

    def test_wrong_or_incomplete_batch_is_not_a_clean_report(self):
        (self.root / 'file.txt').write_text('Example')
        self.commit()
        original = module.subprocess.run
        for reply in [b'wrong blob 0\n\n', b'', b'unknown missing\n']:
            def run(args, **kwargs):
                result = original(args, **kwargs)
                if 'cat-file' in args and '--batch' in args:
                    result.stdout = reply
                return result

            with self.subTest(reply=reply), patch.object(module.subprocess, 'run', side_effect=run):
                report = module.audit(self.root)
                self.assertFalse(report['complete'])
                self.assertTrue(report['issues'])

    def test_truncated_body_and_extra_data_are_rejected(self):
        for reply in [b'a blob 3\nab', b'a blob 3\nabc\nextra']:
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                list(module.read_batch(lambda *_: reply, [(b'a', b'blob', 3)]))
