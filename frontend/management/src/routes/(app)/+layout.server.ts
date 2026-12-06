import { redirect } from '@sveltejs/kit';
import { api } from '#lib/management-api.ts';
import type { Me } from '#lib/types.ts';
import type { LayoutServerLoad } from './$types';

const SECURITY = '/account/security';
// These guards look at the ROUTE, not the URL. Reading `url.pathname` makes SvelteKit re-run this layout (and, through `await parent()`,
// every page under it) whenever the query string changes too, so each `?tab=` or filter click refetched the whole page. `route.id` only
// changes when the page itself does. All the guarded screens are fixed routes, so nothing is lost; a dynamic id never mattered here.
const HOME = '/(app)';
const NO_ACCESS = '/(app)/no-access';
const APP_PICKER = '/(app)/app';
const PASSWORD = '/(app)/account/password';
const SECURITY_ROUTE = '/(app)/account/security';
const PARENT_PORTAL = '/(app)/member';
const OPEN_WHILE_ENROLLING = [SECURITY_ROUTE, PASSWORD];
/** On the bare domain (club picker) only the picker and the account screens exist. */
const PLATFORM_ROUTES = [HOME, PASSWORD, SECURITY_ROUTE];

/**
 * (app) contract, on top of the root's `auth`, `lang`, `mode`, `branding`:
 *   club mode:     `me` (the /me payload)
 *   platform mode: `clubs` lists the user's clubs (with absolute `url`s)
 * `me` is typed non-null for the feature pages. It is only really null on the picker, /no-access and the account
 * screens while MFA enrolment is pending; the guards above keep every other page away from that state.
 */
export const load: LayoutServerLoad = async ({ locals, route, url, fetch }) => {
	const a = locals.auth;
	const routeId = route.id ?? '';
	// `url` is only read here, where the answer is a redirect: the layout never carries on to depend on it.
	if (a.status === 'anonymous') redirect(303, `/login${url.pathname !== '/' ? `?next=${encodeURIComponent(url.pathname + url.search)}` : ''}`);
	if (a.status === 'mfa_pending') redirect(303, '/login/mfa');
	if (a.status === 'no_access' && routeId !== NO_ACCESS) redirect(303, '/no-access');
	if (a.status === 'mfa_enrollment_required' && !OPEN_WHILE_ENROLLING.includes(routeId)) redirect(303, `${SECURITY}?required=1`);
	if (a.status === 'authenticated' && routeId === NO_ACCESS) redirect(303, '/');
	if (locals.mode === 'platform' && !PLATFORM_ROUTES.includes(routeId)) redirect(303, '/');
	// '/(app)/member/' with the slash: '/(app)/members' (the staff list) must not count as the parent portal.
	const parentRoute = routeId === PARENT_PORTAL || routeId.startsWith(`${PARENT_PORTAL}/`);
	if (locals.mode === 'club' && a.status === 'authenticated' && !a.me && !parentRoute && routeId !== APP_PICKER && !OPEN_WHILE_ENROLLING.includes(routeId)) redirect(303, '/member');

	// Staff who open the member app: /me only says the club has a shop, not whether it is open to members right now.
	let shopOpen: boolean | null = null;
	if (parentRoute && locals.mode === 'club' && a.status === 'authenticated' && a.me?.features?.includes('shop')) {
		const access = await api<{ shop_enabled: boolean }>('GET', '/portal/access', { f: fetch });
		shopOpen = access.ok ? access.data?.shop_enabled === true : null;
	}

	// Volunteer shifts of the club's tournaments: the member app links to them only while there are some (the API answers 404 without the feature).
	let volunteerShifts = false;
	if (parentRoute && locals.mode === 'club' && a.status === 'authenticated') {
		const shifts = await api<{ results: unknown[] }>('GET', '/portal/tournaments', { f: fetch });
		volunteerShifts = shifts.ok && (shifts.data?.results.length ?? 0) > 0;
	}

	return {
		me: (a.status === 'authenticated' ? a.me : null) as Me,
		clubs: locals.myClubs,
		shopOpen,
		volunteerShifts
	};
};
