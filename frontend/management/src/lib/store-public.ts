import type { ShopProduct } from '#lib/portal-shop.ts';

/** The anonymous public store (`/public/store`, no login). Products have the member catalog's shape, without people or beneficiaries. */
export type StoreProduct = ShopProduct;

export type StoreCatalog = {
	open: boolean;
	closed_message: string;
	payment_instructions: string;
	products: StoreProduct[];
};

export type StoreCartLine = {
	id: string;
	name: string;
	variant: string;
	product_id: string;
	variant_id: string | null;
	quantity: number;
	unit_price: string;
	ordering_deadline: string | null;
	estimated_delivery: string | null;
	personalization_name: string;
	personalization_number: string;
};

/** POST /public/store/orders: 201 body. `payment_url` is set when an online payment provider is configured. */
export type StoreOrderCreated = { order_id: string; number: string; total: string; token: string; payment_url: string | null };

/** GET /public/store/orders/{token}. */
export type StoreOrder = {
	number: string;
	total: string;
	payment_status: string;
	fulfillment_status: string;
	lines: { id?: string; name: string; variant?: string; quantity: number; amount: string }[];
	payment_url: string | null;
	created: string;
};

export const CART_KEY = 'rosterchief:store:cart';
export const MAX_LINES = 100;

/** The cart as the API wants it: no local ids or display names. */
export const orderLines = (cart: StoreCartLine[]) => cart.map(({ id: _id, name: _name, variant: _variant, ...line }) => line);
