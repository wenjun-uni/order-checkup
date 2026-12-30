# 订单体检站 · 开发指南

[使用说明](README.md) · [English](README.en.md)

## 运行路径

```mermaid
flowchart TD
    A["订单 CSV"] --> B["校验字段与币种"] --> C["按订单号去重"] --> D["筛选月份与汇总"]
    D --> E["summary.json"]
    D --> F["套用 HTML 模板"] --> G["report.html"]
```

`analyze.py` 内的 `read_orders` 处理输入，`summarize` 汇总已支付订单，`render` 读取 `report.template.html`。先校验并去重，再按月过滤。检查月报时，异常行可能来自范围外的月份。不要对同一订单的多行商品直接求和。

## 怎样验证改动

1. 执行 `python3 -m unittest discover -s tests -v`。再运行 `python3 analyze.py examples/orders.csv --out output`，核对 13 行中有 1 行重复，实收合计 79.40。
2. 复制样例并保留同一币种，指定 `--currency USD`，逐一核对 HTML、JSON 和终端使用同一代码，金额没有换算。
3. 再构造一份含两个不同币种的 CSV，确认程序拒绝混合汇总。用临时目录存放测试报告。

## 后续计划

- 为多行订单提供先按订单号分组再校验的可选模式。
- 在异常清单中给出对应列名和建议修正格式。
