"""订单体检站：校验 CSV，生成离线经营报告。"""
import argparse
import csv
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from html import escape
from pathlib import Path
from string import Template


COLUMNS = 'order_id date product category quantity unit_price status'.split()
LABELS = dict(zip(COLUMNS, '订单号 日期 商品 分类 数量 单价 状态'.split()))
STATUS = {'paid': '已支付', 'refunded': '已退款', 'pending': '待支付'}
ZERO = Decimal('0.00')


class InputError(ValueError):
    pass


@dataclass(frozen=True)
class Order:
    row: int
    order_id: str
    date: str
    product: str
    category: str
    quantity: int
    unit_price: Decimal
    status: str


@dataclass
class Ledger:
    orders: list[Order] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    total_rows: int = 0
    currency: str = "CNY"

    def orders_in(self, month):
        if month is None:
            return self.orders
        return [order for order in self.orders if order.date[:7] == month]


def parse_month(value):
    message = '月份须为真实存在的 YYYY-MM，例如 2026-02'
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}', value):
        raise argparse.ArgumentTypeError(message)
    try:
        date.fromisoformat(value + '-01')
    except ValueError:
        raise argparse.ArgumentTypeError(message) from None
    return value


def validate(row, values):
    problems = [f'{LABELS[key]}不能为空' for key in COLUMNS if not values[key]]
    day = values['date']
    if day:
        try:
            if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', day):
                raise ValueError
            date.fromisoformat(day)
        except ValueError:
            problems.append('日期须为真实存在的 YYYY-MM-DD 日期')
    qty = values['quantity']
    if qty and (not re.fullmatch(r'[0-9]+', qty) or not qty.strip('0')):
        problems.append('数量须为正整数')
    price = values['unit_price']
    if price:
        try:
            if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', price):
                raise InvalidOperation
            amount = Decimal(price)
            if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
                raise InvalidOperation
        except InvalidOperation:
            problems.append('单价须为非负有限金额，最多两位小数')
    if values['status'] and values['status'] not in STATUS:
        problems.append('状态须为 paid、refunded 或 pending')
    if problems:
        return None, '；'.join(problems)
    return Order(row, values['order_id'], day, values['product'], values['category'],
                 int(qty), amount or ZERO, values['status']), ''


# csv.reader(strict=True) 仍允许未加引号的字段中出现裸引号。
# 对含有字面引号的结果核对原记录，区分合法的双写引号与裸引号。
CSV_FIELD = r'(?:"(?:[^"]++|"")*+"|[^",\r\n]*+)'
CSV_RECORD = re.compile(rf'{CSV_FIELD}(?:,{CSV_FIELD})*+(?:\r\n|\r|\n)?')


def currency_code(value):
    value = value.strip()
    if not re.fullmatch(r'[A-Za-z]{3}', value):
        raise InputError('币种代码须为三个英文字母，例如 CNY 或 USD')
    return value.upper()


def parse_currency(value):
    try:
        return currency_code(value)
    except InputError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def read_orders(source, currency='CNY'):
    ledger = Ledger(currency=currency_code(currency))
    first = {}
    header = None
    record = []

    def lines():
        for line in source:
            record.append(line)
            yield line

    reader = csv.reader(lines(), strict=True)
    try:
        while True:
            start = reader.line_num + 1  # 多行引号字段：记录首个物理行号。
            record.clear()
            cells = next(reader, None)
            if cells is None:
                break
            if not cells:
                continue
            if any('"' in cell for cell in cells) and not CSV_RECORD.fullmatch(''.join(record)):
                raise InputError(f'第 {start} 行 CSV 格式错误：字段内的双引号须按 CSV 规则成对转义')
            if header is None:
                header = [cell.strip() for cell in cells]
                missing = [key for key in COLUMNS if key not in header]
                if missing:
                    raise InputError('缺少必需列：' + '、'.join(missing))
                if len(header) != len(set(header)):
                    raise InputError('表头包含重复列名，请为每一列使用唯一名称')
                continue
            ledger.total_rows += 1
            kind = 'invalid'
            if len(cells) != len(header):
                message = f'本行有 {len(cells)} 列，表头有 {len(header)} 列，请检查分隔逗号'
                order_id = ''
            else:
                values = dict(zip(header, (cell.strip() for cell in cells)))
                # Reject conflicting units even in duplicate, invalid or out-of-month records.
                if 'currency' in values:
                    try:
                        unit = currency_code(values['currency'])
                    except InputError as exc:
                        raise InputError(f'第 {start} 行：{exc}') from None
                    if unit != ledger.currency:
                        raise InputError(f'第 {start} 行币种 {unit} 与报告币种 {ledger.currency} 不符，'
                                         '请先分币种拆表，再用 --currency 指定币种')
                order_id = values['order_id']
                order, message = validate(start, values)
                if order is not None:
                    if order_id not in first:
                        first[order_id] = start
                        ledger.orders.append(order)
                        continue
                    kind = 'duplicate'
                    message = f'订单号重复，已保留第 {first[order_id]} 行'
            ledger.errors.append(dict(row=start, order_id=order_id, kind=kind, message=message))
    except csv.Error as exc:
        raise InputError(f'第 {start} 行附近 CSV 格式错误，请检查引号和字段长度（{exc}）') from None
    return ledger


def summarize(ledger, selected_month=None):
    orders = ledger.orders_in(selected_month)
    counts = Counter(o.status for o in orders)
    issues = Counter(e['kind'] for e in ledger.errors)
    monthly = {}
    paid_units = 0
    # 为乘法、累计进位及小数部分预留足够精度，不依赖默认的 28 位。
    with localcontext() as ctx:
        ctx.prec = max([28] + [o.unit_price.adjusted() + len(str(o.quantity)) + 4
                               for o in orders]) + len(str(len(orders)))
        for o in orders:
            if o.status == 'paid':
                month = o.date[:7]
                monthly[month] = monthly.get(month, ZERO) + o.unit_price * o.quantity
                paid_units += o.quantity
        revenue = sum(monthly.values(), ZERO)
    return dict(currency=ledger.currency, total_rows=ledger.total_rows, valid_rows=len(ledger.orders), invalid_rows=issues['invalid'],
                duplicate_rows=issues['duplicate'], selected_month=selected_month,
                matched_rows=len(orders), paid_orders=counts['paid'],
                refunded_orders=counts['refunded'], pending_orders=counts['pending'],
                revenue=f'{revenue:.2f}', paid_units=paid_units,
                by_month={k: f'{v:.2f}' for k, v in sorted(monthly.items())}, errors=ledger.errors)


def money(text):
    return f'{Decimal(text):,.2f}'


def render(ledger, s, filename):
    unit = currency_code(s['currency'])
    month_label = escape(s['selected_month'] or '全部月份')
    orders = ledger.orders_in(s['selected_month'])
    days = sorted(o.date for o in orders)
    months = s['by_month']
    peak = max(map(Decimal, months.values()), default=ZERO)
    bars = []
    for month, value in months.items():
        percent = Decimal(value) / peak * 100 if peak else 0
        bars.append(f'<li><time>{month}</time><span class="track"><i style="width:{percent:.3f}%"></i></span>'
                    f'<b>{unit} {money(value)}</b></li>')
    status_rows, segments = [], []
    for status, name in STATUS.items():
        count = s[status + '_orders']
        status_rows.append(f'<li><span><i class="dot {status}"></i>{name}</span><strong>{count} <small>单</small></strong></li>')
        if count:
            segments.append(f'<i class="{status}" style="flex:{count}"></i>')
    rows = []
    for o in orders:
        cells = (escape(o.order_id), escape(o.date), escape(o.product), escape(o.category),
                 o.quantity, f'{unit} {money(o.unit_price)}', f'<span class="pill {o.status}">{STATUS[o.status]}</span>')
        rows.append('<tr>' + ''.join(f'<td>{v}</td>' for v in cells) + '</tr>')
    errors = ''.join(f'<li><b>第 {e["row"]} 行</b><span>{escape(e["message"])}'
                     + (f' <small>· {escape(e["order_id"])}</small>' if e['order_id'] else '') + '</span></li>'
                     for e in ledger.errors)
    n = len(ledger.errors)
    details = (f'<details><summary>查看 {n} 条逐行说明</summary><ul class="issues">{errors}</ul></details>' if n else '')
    period = (f'{days[0]} 至 {days[-1]}' if days else '暂无有效订单')
    empty_table = ('该月没有有效订单，可查看其他月份或生成全期报告。' if s['selected_month']
                   else '暂无有效订单')
    template = Path(__file__).with_name('report.template.html').read_text(encoding='utf-8')
    return Template(template).substitute(s, source=escape(filename), month_label=month_label, period=period, amount=money(s['revenue']),
            month_count=len(months), bars=''.join(bars) or '<li class="empty">暂无已支付订单</li>',
            status_rows=''.join(status_rows), segments=''.join(segments), issues=n, details=details,
            quality='建议核对原表' if n else ('未发现问题' if ledger.orders else '暂无数据'),
            rows=''.join(rows) or f'<tr><td colspan="7" class="empty">{empty_table}</td></tr>')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', type=Path, help='UTF-8 订单 CSV 文件')
    parser.add_argument('--out', type=Path, default=Path('output'), help='报告目录（默认 output）')
    parser.add_argument('--month', type=parse_month, metavar='YYYY-MM', help='按订单日期选取整月，默认全部月份')
    parser.add_argument('--currency', type=parse_currency, default='CNY', metavar='CODE',
                        help='全表使用的三字母币种代码，默认 CNY。不进行汇率换算')
    args = parser.parse_args(argv)
    try:
        with args.csv.open(encoding='utf-8-sig', newline='') as source:
            ledger = read_orders(source, currency=args.currency)
        summary = summarize(ledger, args.month)
        report = render(ledger, summary, args.csv.name)
        args.out.mkdir(exist_ok=True, parents=True)
        (args.out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (args.out / 'report.html').write_text(report, encoding='utf-8')
    except UnicodeDecodeError:
        print('读取失败：请将订单文件保存为 UTF-8 编码。', file=sys.stderr)
        return 1
    except (InputError, OSError, ArithmeticError, ValueError) as exc:
        print(f'生成失败：{exc}', file=sys.stderr)
        return 1
    print(f'体检完成（{args.month or "全部月份"}）：有效订单 {summary["matched_rows"]} 单，实收 {summary["currency"]} {summary["revenue"]}。报告目录：{args.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
