# Public web store API

Anonymous ordering under `/api/v1/public/store` on a club host (no login). Source: `api/routers/public_store.py`; checkout validation shared with the member portal lives in `shop/services/checkout.py`.

## Using the store from another website

A club can embed its store on its own website (any domain) by calling this API straight from the browser.

1. In **Shop settings > Public store** the club lists the addresses of its websites (`embed_origins`, e.g. `https://www.myclub.be`; https only, no path). Optional: `public_terms_url` (shown by the site) and `public_unpaid_expiry_days` (cancel unpaid public orders after N days and release their stock; empty = never).
2. **Reading is open to every website** (`Access-Control-Allow-Origin: *`): `GET /public/store/status`, `GET /public/store` and `GET /public/store/products/{slug}`. Responses are cacheable for 60 seconds.
3. **Ordering is only for the listed websites**: `POST /public/store/orders`, `GET /public/store/orders/{token}` and `POST /public/store/orders/{token}/pay` answer the CORS preflight and carry `Access-Control-Allow-Origin: <that origin>` only for a listed origin. Any other website gets no CORS headers (the browser refuses) and a direct call with its `Origin` header gets **403**. `GET /public/store/status` tells a website whether it is allowed (`ordering_allowed`, based on the `Origin` header the browser sends).
4. `return_url` (order and pay) may be an address on a listed website, so buyers come back to the club's own site after paying (`https://www.myclub.be/shop/thanks?order=...`); any other website is 422.

Flow: `status` (open? terms, contact, currency) -> `products` (names, prices, **absolute** picture addresses, gallery, variants, availability) -> `POST orders` (with a `checkout_id` UUID kept for retries; the response has the order `token` and, when the club takes online payments, a `payment_url` to send the buyer to) -> `GET orders/{token}` to show the status. Prices in the cart (`unit_price`) are only a staleness check: the server prices the order and answers 409 `cart_changed` when something moved.

In production these requests pass through the management app's proxy (`frontend/management/src/lib/server/cors.ts`): it forwards `Origin` and the preflight headers to Django for `/api/v1/public/store` only, and only when the `Origin` is not the page's own.

Embedders must keep the hidden `website` field out of their own forms' data (it is the honeypot) and must not call the API from a server for many buyers (rate limits are per client address).

## Switches
- `ShopSettings.public_shop_open` (default off) and `public_closed_message` control the store; they are independent of `shop_open` (members). Both are in `GET/PUT /shop/settings`.
- `Product.show_in_public_store` (default off) offers a product; only active, public merchandise is listed (422 `show_in_public_store` for other types).

## Endpoints
- `GET /public/store/status` -> `{open, closed_message, club_name, currency, contact_email, terms_url, prices_include_vat, online_payment, payment_instructions, ordering_allowed}`.
- `GET /public/store` -> `{open, closed_message, payment_instructions, products[]}`; a product is `{id, slug, name, category, category_id, description, image_url, images[{url, alt}], price, vat_rate, in_stock, next_ordering_window, personalization_enabled, variants[{id, name, effective_price, in_stock}], files[{title, url}]}`. Addresses are absolute. `vat_rate` is the percentage contained in the price, null when the club shows no VAT. The list is empty while closed.
- `GET /public/store/products/{slug}` -> one product (404 while closed or when it is not offered).
- `POST /public/store/orders` body `{checkout_id, name, email, lines[{product_id, variant_id?, quantity, unit_price, ordering_deadline?, estimated_delivery?, personalization_name?, personalization_number?}], discount_code?, return_url?, website}` -> 201 `{order_id, number, total, token, payment_url}`. Idempotent on `checkout_id`. `website` is a honeypot (must stay empty).
- `GET /public/store/orders/{token}` -> `{number, total, payment_status, fulfillment_status, lines[{name, variant, quantity, amount}], payment_url, created}`.
- `POST /public/store/orders/{token}/pay` body `{return_url}` -> `{payment_url}`.

## Errors
- 404: platform host, club without the shop feature, unknown token.
- 409 `store_closed`, `cart_changed`, `insufficient_stock`, `no_provider`, `already_paid`, `order_cancelled`.
- 403: a browser request from a website the club did not list (ordering, receipt, pay).
- 422 `{detail, code, errors}`: invalid cart, unknown product, bad discount code, `return_url` not a relative path, the club's own host or a listed website.
- 429 `rate_limited` with `Retry-After`: per address (and per email for orders, and wrong discount codes).

## Notes
- A buyer whose email matches a member is linked to that member; anyone else gets no member record, their name and email are kept on the order (`Order.payer_name` / `payer_email`, `payers.resolve_payer`). Orders with a `public_token` are hidden from the member portal's order history; the token is the only way to look them up.
- A payment link is created at checkout when a provider is configured and something is due; otherwise `payment_url` is null and `/pay` can be used later.
- The "placed" notification/email is the existing one (no token link).
