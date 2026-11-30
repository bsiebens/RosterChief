import { error } from '@sveltejs/kit';
import { api } from '#lib/management-api.ts';
import type { PublicSchedule, TournamentDetail } from '#lib/tournaments-public.ts';
import type { PageServerLoad } from './$types';

const VIEWS = ['upcoming', 'results', 'standings'] as const;

/** A venue screen (TV, projector): `/screen` rotates through everything, `/screen/<view>` shows one. `?seconds=` sets the time per page. */
export const load: PageServerLoad = async ({ params, url, fetch }) => {
	const view = (params.view ?? '') as '' | (typeof VIEWS)[number];
	if (view && !VIEWS.includes(view)) error(404);
	const slug = encodeURIComponent(params.slug);
	const [detail, schedule] = await Promise.all([api<TournamentDetail>('GET', `/public/tournaments/${slug}`, { f: fetch }), api<PublicSchedule>('GET', `/public/tournaments/${slug}/schedule`, { f: fetch })]);
	if (!detail.ok || !detail.data || !schedule.ok || !schedule.data) error(detail.status === 404 ? 404 : 500);
	if (String(detail.data.year) !== params.year) error(404);
	const seconds = Math.min(600, Math.max(5, Number(url.searchParams.get('seconds')) || 15));
	return { view, seconds, detail: detail.data, schedule: schedule.data };
};
