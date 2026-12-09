import { api } from '#lib/management-api.ts';
import type { ShopStatus } from '#lib/shop-orders.ts';
import type { LayoutServerLoad } from './$types';

/** Whether the shop is open for members and for the public store, for the banners on every shop page (the public status endpoint: any shop permission may read it). */
export const load: LayoutServerLoad = async ({ fetch, parent }) => {
	const { me } = await parent();
	if (!me?.features?.includes('shop')) return { shopStatus: null as ShopStatus | null };
	const res = await api<ShopStatus>('GET', '/public/shop/status', { f: fetch });
	return { shopStatus: res.ok ? (res.data ?? null) : null };
};
