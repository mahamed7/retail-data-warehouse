# Use it with your own shop

Give it the sales file you already keep, in Excel or CSV, and it builds a private dashboard
for your shop on your own computer. There are no accounts or hosting yet, so nothing is uploaded.

```bash
python pipeline/run_shop.py sales.xlsx --shop "Hodan Mini Market"
```

You need the setup from [Run it yourself](../README.md#run-it-yourself) (Python and PostgreSQL 16) first.
Try it with [`examples/shop_sales.csv`](../examples/shop_sales.csv).

## What the file needs

One row per product sold, with a heading row. The heading can sit below a title.

| Column | Needed? | Names it recognises (also `--map`) |
| --- | --- | --- |
| Date | yes | Date, Sale date, Taariikh |
| Product | yes | Product, Item, Description, Alaab, Badeecad |
| Quantity | yes | Quantity, Qty, Units, Tirada. Fractions such as 1.5 kg are fine |
| Price or total | one of them | Price, Unit price, Qiimaha / Total, Amount, Wadarta |
| Receipt number | no | Receipt no, Invoice, Order id. Without it, every row counts as its own order |
| Cost | no | Cost, Buying price. Without it, a product has no margin |
| Customer, phone, email | no | Customer, Macmiil, Phone, Telefoon. No customer means a walk-in |
| Payment, branch, category, discount, status, channel, time, SKU | no | Any payment method, branch or category works |

If a column has another name, point to it: `--map product="Item sold" --map date="When"`.

## Options

| Option | Use it when |
| --- | --- |
| `--currency SLSH` | the amounts are not in US dollars. One file must use one currency |
| `--date-order mdy` | dates are written month first. Normally this is worked out from the file |
| `--fill-down-dates` | the date is only written on the first sale of each day |
| `--sheet January` | the workbook has several sheets. Only one sheet is imported |
| `--skip-bad-rows` | you accept leaving out the rows that have problems |

## When rows have mistakes

Nothing is guessed and nothing disappears quietly. If any row cannot be understood, the import
stops, the dashboard stays as it was, and every problem is listed with its row number:

```text
5 row(s) need fixing:
  row 6: date '31/02/2026' is not a date
  row 7: quantity 'two' is not a number
```

The full list is saved as `rejected_rows.csv`, which opens in Excel.

## Good to know

- **A new file replaces the old one.** Import the full sales list each time, not only the new days.
- **Your data stays private.** Each shop has its own database and its own folder in `data/shops/`,
  which Git ignores. The tool refuses to write a real shop's figures into the public demo folder.
  Customer names and phone numbers are stored in your database, so protect the computer it runs on.
- **Refunds:** give the original sale the status `Returned`. A negative quantity is rejected, because
  it would otherwise leave the original sale counted as revenue.
- **Costs:** if a product's cost changes, the latest cost is used for all its sales, so older margins
  are approximate. The import tells you when this happens.
- **Weekends:** the calendar treats Friday as the day off.
