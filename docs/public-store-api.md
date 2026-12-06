# Public web store API

Anonymous ordering under `/api/v1/public/store` on a club host (no login). Source: `api/routers/public_store.py`; checkout validation shared with the member portal lives in `shop/services/checkout.py`.

## Switches
- `ShopSettings.public_shop_open` (default off) and `public_closed_message` control the store; they are independent of `shop_open` (members). Both are in `GET/PUT /shop/settings`.
- `Product.show_in_public_store` (default off) offers a product; only active, public merchandise is listed (422 `show_in_public_store` for other types).

## Endpoints
- `GET /public/store` -> `{open, closed_message, payment_instructions, products[]}` (products as in the member catalogue; empty while closed).
- `POST /public/store/orders` body `{checkout_id, name, email, lines[{product_id, variant_id?, quantity, unit_price, ordering_deadline?, estimated_delivery?, personalization_name?, personalization_number?}], discount_code?, return_url?, website}` -> 201 `{order_id, number, total, token, payment_url}`. Idempotent on `checkout_id`. `website` is a honeypot (must stay empty).
- `GET /public/store/orders/{token}` -> `{number, total, payment_status, fulfillment_status, lines[{name, variant, quantity, amount}], payment_url, created}`.
- `POST /public/store/orders/{token}/pay` body `{return_url}` -> `{payment_url}`.

## Errors
- 404: platform host, club without the shop feature, unknown token.
- 409 `store_closed`, `cart_changed`, `insufficient_stock`, `no_provider`, `already_paid`, `order_cancelled`.
- 422 `{detail, code, errors}`: invalid cart, unknown product, bad discount code, `return_url` not a relative path or on the club's own host.
- 429 `rate_limited` with `Retry-After`: per address (and per email for orders, and wrong discount codes).

## Notes
- The buyer becomes a login-less `Member` found/created by email (`payers.external_payer`). Orders with a `public_token` are hidden from the member portal's order history; the token is the only way to look them up.
- A payment link is created at checkout when a provider is configured and something is due; otherwise `payment_url` is null and `/pay` can be used later.
- The "placed" notification/email is the existing one (no token link).
