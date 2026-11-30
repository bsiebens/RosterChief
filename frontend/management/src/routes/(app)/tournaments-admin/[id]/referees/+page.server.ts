import { loadOr } from '#lib/tournaments-server.ts';
import type { MatchDoc } from '#lib/tournaments.svelte.ts';
import type { PageServerLoad } from './$types';

export type TimeOff = { date: string; start: string; end: string };
export type PoolReferee = {
	id: string;
	member_id: string | null;
	name: string;
	is_external: boolean;
	unavailable: TimeOff[];
	max_games_per_day: number | null;
	note: string;
	game_count: number;
	minutes: number;
	warning_count: number;
	fee: string | null;
	amount: string;
};
export type RefereeProblem = 'overlap' | 'turnaround' | 'unavailable' | 'playing' | 'consecutive' | 'daily_max';
export type PlannedGame = {
	match: MatchDoc;
	starts_at: string;
	ends_at: string;
	missing: number;
	required: number;
	required_override: number | null;
	referees: { referee_id: string | null; assignment_id: string; name: string; auto: boolean; problems: RefereeProblem[] }[];
	/** Pool referee id -> why they should not be added to this game. */
	blocked: Record<string, RefereeProblem[]>;
};
export type RefereeDoc = {
	fee: string;
	total_amount: string;
	settings: { per_match: number; max_consecutive: number; break_minutes: number; turnaround_minutes: number };
	referees: PoolReferee[];
	games: PlannedGame[];
	open_places: number;
	warning_count: number;
	unscheduled_count: number;
};

export const load: PageServerLoad = async ({ fetch, parent, params }) => {
	await parent();
	const { data, status } = await loadOr<RefereeDoc>(fetch, `/tournaments/${params.id}/referees`);
	return { planning: data, error: data ? null : status };
};
