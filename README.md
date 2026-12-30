# 订单体检站

![Order Checkup](showcase/cover.svg)

[English](README.en.md) · [架构、开发与路线图](DEVELOPMENT.md) · [自动测试](https://github.com/wenjun-uni/order-checkup/actions/workflows/checks.yml) · **[示例报告](https://wenjun-uni-projects.wenjunzeng.chatgpt.site/demo/order-checkup/)** · [发布版本](https://github.com/wenjun-uni/order-checkup/releases)

把订单 CSV 转成可离线阅读的 HTML 经营报告和便于对账的 JSON 摘要。报告按月汇总已支付金额与件数，并给出重复订单和异常记录在原表中的行号。所有计算使用 Python 标准库，在本机完成。

![Order Checkup · 示例画面](showcase/preview.png)

## 用示例生成第一份报告

准备 Python 3.12 或更高版本，无需安装其他依赖。进入仓库目录后运行以下命令。

```sh
python3 analyze.py examples/orders.csv --out output
```

双击 `output/report.html` 查看报告，或打开 `output/summary.json` 检查结构化结果。示例为虚构的文具订单，特意保留了日期、金额等错误以演示异常检测。

| 示例对账项 | 预期结果 |
| --- | --- |
| 记录总数 | 13 行，含 6 行有效、6 行无效和 1 行重复 |
| 已支付 | 4 单，共 7 件 |
| 1 月与 2 月实收 | 49.30 和 30.10，合计 79.40 |

只看一个月时，使用单独的输出文件夹，避免覆盖已有报告。

```sh
python3 analyze.py examples/orders.csv --month 2026-02 --out output/february
```

## 换用自己的订单

将输入路径改为自己的 UTF-8 CSV。支持 BOM 和额外列，必需列名不能重复。建议先在仓库外准备输入与报告目录。保留根目录的 `report.template.html`，生成报告时程序会读取它。

| 列名 | 格式 |
| --- | --- |
| `order_id` | 非空文本，保留前导零 |
| `date` | 真实日期，按 `YYYY-MM-DD` 填写 |
| `product`、`category` | 非空商品名称和分类 |
| `quantity` | 正整数 |
| `unit_price` | 非负数，最多两位小数 |
| `status` | `paid` 已支付、`pending` 待支付、`refunded` 已退款 |
| `currency`（可选） | 与报告一致的三字母币种代码，例如 `USD`，提供此列后每行都要填写 |

程序先校验全表，再按订单号保留第一条有效记录，最后筛选月份。月报中的异常清单仍覆盖全表。同一订单的多行商品会按重复记录处理，使用前请先整理为一单一行。

实收金额只累计已支付订单的数量乘单价，退款订单不计入实收，也不另行扣减。报告包含订单明细，请按原始订单的保密要求保存。

## 指定币种

默认使用 `CNY`。如果整张表是美元订单，使用以下命令。请将 `orders-usd.csv` 换成自己的文件。

```sh
python3 analyze.py orders-usd.csv --currency USD --out output/usd
```

终端、HTML 和 `summary.json` 的 `currency` 字段会显示大写代码。程序只校验三个英文字母的格式，不核验代码是否已发行，不换算汇率。单价仍最多两位小数。缺少 `currency` 列时无法判断原始币种，请先确认全表金额单位。提供该列时程序会在去重和筛选月份前核对币种。遇到空白、格式错误或不一致的代码会停止生成报告。请先按币种分表，再分别生成报告。

## 验证

```sh
python3 -m unittest discover -s tests -v
```

测试覆盖币种一致性、样例对账、月末边界、小数精度、重复订单、空输入、异常行号、输出错误和 HTML 转义。

## 相关项目

[CatalogLink](https://github.com/wenjun-uni/cataloglink) · [Contact Sheet Review](https://github.com/wenjun-uni/contact-sheet-review) · [作品目录](https://github.com/wenjun-uni/wenjun-uni)

## 许可范围

本项目的原创代码采用 [MIT 许可](LICENSE)。上游代码、第三方数据、素材和商标分别遵循原有条款。
