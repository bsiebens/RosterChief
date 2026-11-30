import { api } from '#lib/management-api.ts';
import type { PageServerLoad } from './$types';

/** Operators change the basics and the status here; the home team (and so the list of teams) is the managers'. */
export const load: PageServerLoad = async ({ fetch, parent }) => {
	const { me } = await parent();
	if (!me.can_manage_tournaments) return { teams: [] };
	const teams = await api<{ id: string; name: string }[]>('GET', '/members/teams', { f: fetch });
	return { teams: teams.data ?? [] };
};
