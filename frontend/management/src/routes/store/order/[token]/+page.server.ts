import { error } from '@sveltejs/kit';
import { api } from '#lib/management-api.ts';
import type { StoreCatalog, StoreOrder } from '#lib/store-public.ts';
import type { PageServerLoad } from './$types';

/** GET /public/store/orders/{token}: the private link is the only credential. The payment instructions come from the catalog (optional). */
export const load: PageServerLoad = async ({ params, fetch, setHeaders }) => {
	setHeaders({ 'cache-control': 'private, no-store', 'x-robots-tag': 'noindex, nofollow' });
	const [res, catalog] = await Promise.all([
		api<StoreOrder>('GET', `/public/store/orders/${encodeURIComponent(params.token)}`, { f: fetch }),
		api<StoreCatalog>('GET', '/public/store', { f: fetch })
	]);
	if (res.status === 429) error(429, 'rate_limited');
	if (!res.ok || !res.data) error(res.status === 404 ? 404 : 500);
	return { order: res.data, token: params.token, paymentInstructions: catalog.data?.payment_instructions ?? '' };
};
