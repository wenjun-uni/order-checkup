import csv
import io
import json
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory

import analyze

ROOT = Path(__file__).resolve().parents[1]
BASE = dict(order_id='A', date='2024-02-29', product='茶', category='饮品',
            quantity='3', unit_price='0.10', status='paid')
HEADER = ','.join(BASE) + '\n'


def csv_text(*changes):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=BASE)
    writer.writeheader()
    for change in changes:
        writer.writerow(BASE | change)
    return stream.getvalue()


def ledger(text):
    return analyze.read_orders(io.StringIO(text, newline=''))


class AnalysisTests(unittest.TestCase):
    def test_supplied_fixture(self):
        with (ROOT / 'examples/orders.csv').open(encoding='utf-8-sig', newline='') as source:
            s = analyze.summarize(analyze.read_orders(source))
        errors = s.pop('errors')
        self.assertEqual(s, dict(currency='CNY', selected_month=None, matched_rows=6, total_rows=13, valid_rows=6, invalid_rows=6, duplicate_rows=1,
                                 paid_orders=4, refunded_orders=1, pending_orders=1,
                                 revenue='79.40', paid_units=7,
                                 by_month={'2026-01': '49.30', '2026-02': '30.10'}))
        self.assertEqual([e['row'] for e in errors], list(range(8, 15)))
        self.assertTrue(all(e['message'] for e in errors))

    def test_validation(self):
        bad = dict(order_id=['   '], date=['20230228', '2023-02-29', '2024-2-29', ''],
                   product=[''], category=[' '], quantity=['0', '-1', '2.0', 'nan', '1e2', ''],
                   unit_price=['NaN', 'Infinity', '-0.01', '0.001', '1.000', '', '1_0'],
                   status=['完成', 'PAID', ''])
        for key, values in bad.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    s = analyze.summarize(ledger(csv_text({key: value})))
                    self.assertEqual((s['valid_rows'], s['invalid_rows']), (0, 1))
                    self.assertEqual(s['errors'][0]['row'], 2)

    def test_validate_before_dedup_across_statuses(self):
        text = csv_text({'date': 'wrong'}, {'status': 'refunded'}, {}, {'quantity': '-1'},
                        {'order_id': 'B', 'status': 'pending'})
        table = ledger(text)
        s = analyze.summarize(table)
        self.assertEqual([o.status for o in table.orders], ['refunded', 'pending'])
        self.assertEqual([e['kind'] for e in s['errors']], ['invalid', 'duplicate', 'invalid'])
        self.assertIn('第 3 行', s['errors'][1]['message'])
        self.assertEqual((s['revenue'], s['by_month'], s['paid_units']), ('0.00', {}, 0))

    def test_decimal_precision_and_zero_paid_order(self):
        s = analyze.summarize(ledger(csv_text({'quantity': '10', 'unit_price': '12345678901234567890123456789.99'},
                                              {}, {'order_id': 'B', 'date': '2024-01-01', 'unit_price': '0'},
                                              {'order_id': 'C'})))
        self.assertEqual(s['revenue'], '123456789012345678901234567900.20')
        self.assertEqual(list(s['by_month']), ['2024-01', '2024-02'])
        self.assertEqual(s['by_month']['2024-01'], '0.00')
        self.assertEqual(s['paid_units'], 16)

    def test_line_numbers_with_quoted_multiline_and_short_rows(self):
        table = ledger(csv_text({'product': '冰茶, "半糖"\n大杯'}, {}, {'unit_price': '-1'}) + 'B,short\n')
        self.assertEqual(table.orders[0].product, '冰茶, "半糖"\n大杯')
        self.assertEqual([e['row'] for e in table.errors], [4, 5, 6])
        self.assertIn('2 列', table.errors[-1]['message'])

    def test_reordered_extra_columns_and_whitespace(self):
        table = ledger('note,status,quantity,category,product,date,unit_price,order_id\n'
                       '任意,paid, 01 ,杂货, 纸杯 ,2024-01-02, 0.01 , X \n')
        self.assertEqual((table.orders[0].order_id, table.orders[0].product), ('X', '纸杯'))
        self.assertEqual(analyze.summarize(table)['revenue'], '0.01')


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.seen = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        self.seen.append(tag)

    def handle_data(self, data):
        self.text.append(data)


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / 'shop<&>.csv'
        self.out = self.folder / 'output'

    def run_csv(self, data, *options):
        self.source.write_bytes(data)
        return subprocess.run([sys.executable, str(ROOT / 'analyze.py'), self.source.name, '--out', 'output', *options],
                              cwd=self.folder, capture_output=True, text=True)

    def test_usd_in_report_json_and_console(self):
        raw = (HEADER.rstrip() + ',currency\n'
               'A,2024-03-01,Tea,Food,2,19.95,paid, uSd \n').encode()
        proc = self.run_csv(raw, '--currency', 'usd')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('USD 39.90', proc.stdout)
        report = (self.out / 'report.html').read_text()
        self.assertIn('USD 19.95', report)
        self.assertIn('USD 39.90', report)
        self.assertIn('USD</span> 39.90', report)
        self.assertNotIn('¥', report + proc.stdout)
        self.assertNotIn('单位为元', report)
        summary = json.loads((self.out / 'summary.json').read_text())
        self.assertEqual(summary['currency'], 'USD')
        self.assertEqual(summary['by_month'], {'2024-03': '39.90'})
        self.assertEqual(summary['revenue'], '39.90')

    def test_legacy_input_does_not_convert_amounts(self):
        for options, unit in (([], 'CNY'), (['--currency', 'EUR'], 'EUR')):
            with self.subTest(unit=unit):
                proc = self.run_csv(csv_text({}).encode(), *options)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn(unit + ' 0.30', proc.stdout)
                summary = json.loads((self.out / 'summary.json').read_text())
                self.assertEqual((summary['currency'], summary['revenue']), (unit, '0.30'))

    def test_mixed_or_missing_currency_aborts_whole_report(self):
        header = 'currency,' + HEADER
        row = 'USD,A,2024-02-29,Tea,Food,1,2.50,paid\n'
        for unit in ('CNY', '', 'USD!', '€', 'ßD'):
            with self.subTest(unit=unit):
                # Duplicate ID and outside the selected month: it must still fail.
                other = f'{unit},A,2024-03-02,Coffee,Food,1,2.50,paid\n'
                proc = self.run_csv((header + row + other).encode(), '--currency', 'USD', '--month', '2024-02')
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('第 3 行', proc.stderr)
                self.assertFalse(self.out.exists())
        proc = self.run_csv((header + row).encode())
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('USD 与报告币种 CNY 不符', proc.stderr)
        self.assertFalse(self.out.exists())

    def test_invalid_currency_option_fails_before_output(self):
        for value in ('', 'A1B', 'U$', '<b>', 'ＵＳＤ', 'ßD'):
            with self.subTest(value=value):
                proc = self.run_csv(HEADER.encode(), '--currency', value)
                self.assertEqual(proc.returncode, 2)
                self.assertIn('币种代码', proc.stderr)
                self.assertFalse(self.out.exists())

    def test_empty_inputs_produce_zero_reports(self):
        for data in (b'', b'\xef\xbb\xbf', HEADER.encode()):
            with self.subTest(data=data):
                proc = self.run_csv(data)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                s = json.loads((self.out / 'summary.json').read_text())
                self.assertEqual(s['by_month'], {})
                self.assertEqual(s['errors'], [])
                self.assertEqual(s['revenue'], '0.00')
                self.assertIsNone(s.pop('selected_month'))
                self.assertEqual(s.pop('currency'), 'CNY')
                self.assertTrue(all(v == 0 for k, v in s.items() if k not in ('revenue', 'errors', 'by_month')))
                self.assertIn('暂无有效订单', (self.out / 'report.html').read_text())

    def test_month_boundaries_and_global_dedup(self):
        data = csv_text({'date': '2024-01-31'}, {},  # A 在 1 月已被保留。
                        {'order_id': 'B', 'quantity': '0', 'date': '2024-01-31'},
                        {'order_id': 'B', 'date': '2024-02-01', 'unit_price': '0.11'},
                        {'order_id': 'C', 'status': 'pending'},  # 闰年 2 月最后一天
                        {'order_id': 'D', 'status': 'refunded'},
                        {'order_id': 'E', 'date': '2024-03-01'},
                        {'order_id': 'F', 'date': '2023-02-01'}).encode()
        proc = self.run_csv(data, '--month', '2024-02')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        s = json.loads((self.out / 'summary.json').read_text())
        errors = s.pop('errors')
        self.assertEqual([(e['row'], e['kind']) for e in errors], [(3, 'duplicate'), (4, 'invalid')])
        self.assertEqual(s, dict(currency='CNY', total_rows=8, valid_rows=6, invalid_rows=1, duplicate_rows=1,
                                 selected_month='2024-02', matched_rows=3, paid_orders=1,
                                 refunded_orders=1, pending_orders=1, revenue='0.33', paid_units=3,
                                 by_month={'2024-02': '0.33'}))
        html = (self.out / 'report.html').read_text()
        self.assertIn('统计月份 · 2024-02', html)
        parser = Tags()
        parser.feed(html.split('<tbody>')[1].split('</tbody>')[0])
        self.assertEqual(parser.seen.count('tr'), 3)
        self.assertEqual([v for v in parser.text if v in 'ABCDEF'], ['B', 'C', 'D'])

    def test_empty_month_preserves_global_quality(self):
        data = (ROOT / 'examples/orders.csv').read_bytes()
        self.assertEqual(self.run_csv(data).returncode, 0)
        full = json.loads((self.out / 'summary.json').read_text())
        proc = self.run_csv(data, '--month', '9999-12')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        s = json.loads((self.out / 'summary.json').read_text())
        self.assertEqual(s, full | dict(selected_month='9999-12', matched_rows=0, paid_orders=0,
                                        refunded_orders=0, pending_orders=0, revenue='0.00',
                                        paid_units=0, by_month={}))
        report = (self.out / 'report.html').read_text()
        self.assertIn('统计月份 · 9999-12', report)
        self.assertIn('该月没有有效订单', report)
        self.assertIn('第 14 行', report)
        self.assertNotIn('A003', report)

    def test_reject_invalid_months_without_writing(self):
        for value in ('2026-2', '0000-01', '2026-00', '2026-13', '2026-02-01', '２０２６-０２', ''):
            with self.subTest(value=value):
                proc = self.run_csv(HEADER.encode(), '--month', value)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('月份须为真实存在的 YYYY-MM', proc.stderr)
                self.assertNotIn('Traceback', proc.stderr)
                self.assertFalse(self.out.exists())

    def test_html_treats_input_as_text(self):
        payload = '<img src=x onerror="alert(1)">'
        data = csv_text({'order_id': payload, 'product': '<script>1</script>', 'category': '<b>其他</b>'},
                        {'order_id': payload}).encode('utf-8-sig')
        proc = self.run_csv(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        parser = Tags()
        parser.feed((self.out / 'report.html').read_text())
        self.assertNotIn('img', parser.seen)
        self.assertNotIn('script', parser.seen)
        self.assertIn('<script>1</script>', parser.text)
        self.assertIn('<b>其他</b>', parser.text)
        self.assertEqual(parser.seen.count('td'), 7)
        self.assertIn('shop<&>.csv', ''.join(parser.text))

    def test_fatal_errors_have_no_traceback_or_partial_report(self):
        for data, message in [(b'order_id,product\n', '缺少必需列'), ((HEADER + 'A,"open\n').encode(), 'CSV 格式错误'),
                              ((HEADER + 'bad"quote,2\n').encode(), 'CSV 格式错误'),
                              ((HEADER + '"ok"bad,2\n').encode(), 'CSV 格式错误'), (b'\xff', 'UTF-8'),
                              ((HEADER.rstrip() + ',status\n').encode(), '重复列名')]:
            with self.subTest(data=data):
                proc = self.run_csv(data)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(message, proc.stderr)
                self.assertNotIn('Traceback', proc.stderr)
                self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()
