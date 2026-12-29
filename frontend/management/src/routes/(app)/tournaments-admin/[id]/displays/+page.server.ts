import { loadOr } from '#lib/tournaments-server.ts';
import type { PageServerLoad } from './$types';

type Links = { results: { field: { id: string; name: string }; link: { token: string; pin: string } | null }[] };

export const load: PageServerLoad = async ({ fetch, parent, params }) => {
	await parent();
	// one row per field: for the bench sheet per field and the scorekeeper links
	const { data } = await loadOr<Links>(fetch, `/tournaments/${params.id}/scorekeepers`);
	const scorekeepers = data?.results ?? [];
	return { scorekeepers, fields: scorekeepers.map((r) => r.field) };
};
