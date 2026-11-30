import { loadOr } from '#lib/tournaments-server.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, parent, params }) => {
	await parent();
	// only the fields are needed, for the bench sheet per field
	const { data } = await loadOr<{ fields: { id: string; name: string }[] }>(fetch, `/tournaments/${params.id}/schedule`);
	return { fields: data?.fields ?? [] };
};
