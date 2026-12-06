import { error } from '@sveltejs/kit';
import { api } from '#lib/management-api.ts';
import type { StoreCatalog } from '#lib/store-public.ts';
import type { PageServerLoad } from './$types';

/** GET /public/store: no login. Platform host, unknown clubs and clubs with the public store off are a plain 404. */
export const load: PageServerLoad = async ({ fetch }) => {
	const res = await api<StoreCatalog>('GET', '/public/store', { f: fetch });
	if (res.status === 429) error(429, 'rate_limited');
	if (!res.ok || !res.data) error(res.status === 404 ? 404 : 500);
	return { catalog: res.data };
};
