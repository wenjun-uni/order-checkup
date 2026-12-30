# Order Checkup · Offline CSV reports

![Order Checkup](showcase/cover.svg)

[简体中文](README.md) · [Architecture & roadmap · 中文](DEVELOPMENT.md) · [Checks](https://github.com/wenjun-uni/order-checkup/actions/workflows/checks.yml) · **[Sample report](https://wenjun-uni-projects.wenjunzeng.chatgpt.site/demo/order-checkup/)** · [Releases](https://github.com/wenjun-uni/order-checkup/releases)

Turn a UTF-8 order file into a monthly HTML report and a JSON summary. The report identifies rejected rows and duplicates by source line. All calculations run locally with the Python standard library.

![Order Checkup · Sample session](showcase/preview.png)

## Try the sample

Use Python 3.12 or later. Run from the repository root and keep `report.template.html` next to the script.

```sh
python3 analyze.py examples/orders.csv --out output
python3 analyze.py examples/orders.csv --month 2026-02 --out output/february
```

Open `output/report.html` and compare it with `output/summary.json`. The sample includes deliberate errors. Expect six valid records, six invalid records and one duplicate. Four paid orders cover seven units and total 79.40 for the full period.

## Prepare your CSV

Use the [sample headers](examples/orders.csv). Dates use `YYYY-MM-DD`, quantities are positive integers and unit prices are nonnegative with up to two decimal places. Use `paid`, `pending` or `refunded`. Only paid rows contribute to revenue. Combine line items into one row per order before import. The first valid row for an ID wins before the month filter runs.

For a USD file, run `python3 analyze.py orders.csv --currency USD --out output/usd`. The default is CNY. An optional `currency` column can identify the currency. Mixed currencies are rejected. No conversion takes place.

Keep reports as private as the original orders. Use a new output folder for each run. Run `python3 -m unittest discover -s tests -v` to check the parser and report.

## Related projects

[CatalogLink](https://github.com/wenjun-uni/cataloglink) · [Contact Sheet Review](https://github.com/wenjun-uni/contact-sheet-review) · [All projects](https://github.com/wenjun-uni/wenjun-uni)

## License

[MIT](LICENSE) applies to the original code contributed here. Upstream code, third-party data, assets and trademarks retain their own terms.
