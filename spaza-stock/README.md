# Spaza shop stock manager

Flask + SQLite, vanilla JS front end. Owner and staff accounts see different things.

## Run
```bash
pip install -r requirements.txt
export SECRET_KEY="long-random-string"
flask --app app create-user --role owner     # first owner
flask --app app seed-demo                    # optional sample products
python app.py                                # http://127.0.0.1:5000
```
Owners can then add staff accounts from the Team tab.

## Roles
| | Staff | Owner |
|---|---|---|
| Record sales, search products, see low-stock flags | yes | yes |
| See own sales for today | yes | all sales |
| Cost prices, profit, stock value, reports | no | yes |
| Add / edit / delete products, receive stock, correct counts | no | yes |
| Manage accounts | no | yes |
Staff restrictions are enforced on the server: the API never sends cost prices to staff.

## Database design
`users`, `categories`, `products`, `sales`, `sale_items`, `stock_movements`, plus view `product_stock`.
- Stock is the sum of the `stock_movements` ledger (restock, sale, adjustment), so every change has a who, when and why.
- `sale_items` copy price and cost at sale time, so old profit figures stay right when prices change.
- A trigger refuses any movement that would take stock below zero, and sales run in one transaction.
- Money is stored as integer cents. Deleting a product with sales history hides it instead of breaking old records.

## Before real use
Serve with `gunicorn app:app` behind HTTPS, set `SESSION_COOKIE_SECURE=True`, back up `shop.db`.
