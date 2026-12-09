<script lang="ts">
	import { flipScore, scoreLine } from '#lib/score.ts';
	import { onMount } from 'svelte';
	import { ArrowLeft, Bell, CalendarDays, ChartColumn, Check, CircleQuestionMark, Clock, X, Shirt, Info, ListChecks, MapPin, Users, ChevronRight, CircleCheck, ClipboardList, FileText, Handshake, KeyRound, List, ListOrdered, UserRound, UsersRound, Wallet, Whistle } from '@lucide/svelte';
	import { goto, invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import { addressLine, formatDateTime, formatLongDay, formatTime, kindLabelKey, kindStyle, mapsHref, statusLabelKey, statusStyle } from '#lib/events/types.ts';
	import { getLang, t } from '#lib/i18n.svelte.ts';
	import { usePageHeader } from '#lib/header.svelte.ts';
	import { api } from '#lib/management-api.ts';
	import type { CalendarEntry, CoachingDuty, EventExtras, FollowState, OfficiatingOpportunity, OpenTask, PortalEvent, PortalEventDisplay, PortalTask, SharedEvent } from '#lib/portal.ts';
	import { day, money } from '#lib/shop.ts';
	import { pageTitle } from '#lib/title.svelte.ts';
	import AccountMenu from '#lib/components/AccountMenu.svelte';
	import ClubCrest from '#lib/components/ClubCrest.svelte';
	import InstallPush from '#lib/components/InstallPush.svelte';
	import PersonFilter from '#lib/components/PersonFilter.svelte';
	import PortalEventDate from '#lib/components/PortalEventDate.svelte';
	import ReplyRow from '#lib/components/portal/ReplyRow.svelte';
	import EventHero from '#lib/components/portal/EventHero.svelte';
	import MonthPicker from '#lib/components/portal/MonthPicker.svelte';
	import News from '#lib/components/portal/News.svelte';
	import CalendarSync from '#lib/components/portal/CalendarSync.svelte';
	import OfficiatingRow from '#lib/components/portal/OfficiatingRow.svelte';
	import FollowedGames from '#lib/components/portal/FollowedGames.svelte';
	import GameTimelineDialog from '#lib/components/portal/GameTimelineDialog.svelte';
	import RequirementsCard from '#lib/components/portal/RequirementsCard.svelte';
	import PortalAgenda from '#lib/components/portal/PortalAgenda.svelte';
	import MobileHome from '#lib/components/mobile/MobileHome.svelte';
	import HeaderChip from '#lib/components/mobile/HeaderChip.svelte';
	import MobileAgenda from '#lib/components/mobile/MobileAgenda.svelte';
	import MeHub from '#lib/components/mobile/MeHub.svelte';
	import MobilePayments from '#lib/components/mobile/MobilePayments.svelte';
	import PortalWeekGrid from '#lib/components/portal/PortalWeekGrid.svelte';
	import Sheet from '#lib/components/portal/Sheet.svelte';

	let { data } = $props();
	let selected = $state('');
	let busy = $state('');
	let errors = $state<Record<string, string>>({});
	let month = $state(new Date());
	let pickedDay = $state('');
	const dateKey = (date: Date) => [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('-');
	const tab = $derived(page.url.searchParams.get('tab') || page.url.hash.slice(1) || 'home');
	const crewOnly = $derived(tab === 'calendar' && page.url.searchParams.get('crew') === '1');
	const VIEWS = ['month', 'week', 'list'] as const;
	// Without an explicit choice the calendar opens as the list on a phone and as the month on larger screens.
	let phone = $state(false);
	onMount(() => {
		const query = matchMedia('(max-width: 47.99rem)');
		phone = query.matches;
		const update = () => (phone = query.matches);
		query.addEventListener('change', update);
		return () => query.removeEventListener('change', update);
	});
	const view = $derived(VIEWS.find((v) => v === page.url.searchParams.get('view')) ?? (phone ? 'list' : 'month'));
	const mondayOf = (date: Date) => {
		const day = new Date(date.getFullYear(), date.getMonth(), date.getDate());
		day.setDate(day.getDate() - ((day.getDay() + 6) % 7));
		return day;
	};
	let weekStart = $state(mondayOf(new Date()));
	const weekDays = $derived(Array.from({ length: 7 }, (_, i) => new Date(weekStart.getFullYear(), weekStart.getMonth(), weekStart.getDate() + i)));
	const moveWeek = (step: number) => (weekStart = new Date(weekStart.getFullYear(), weekStart.getMonth(), weekStart.getDate() + 7 * step));
	const labels: Record<string, string> = { home: 'portal.home', calendar: 'shell.nav.calendar', news: 'shell.nav.news', me: 'portal.me', forms: 'portal.forms', payments: 'portal.payments', documents: 'portal.tile_documents' };
	// `data.home` is briefly gone while the app navigates away (to the manage app, say): the header code below still runs then, so these reads must not throw.
	const people = $derived(data.home?.people ?? []);
	const viewer = $derived(people.find((person) => person.id === data.home?.viewer));
	const hour = new Date().getHours();
	const greeting = $derived(t(hour < 12 ? 'portal.greeting_morning' : hour < 18 ? 'portal.greeting_afternoon' : 'portal.greeting_evening', { name: viewer?.first_name || viewer?.name || '' }));
	const title = $derived(tab === 'home' ? greeting : t(labels[tab] ?? labels.home));
	const events = $derived(data.home.events.filter((event) => !selected || event.member_id === selected));
	/** The family plus the co-parents who share their calendar, for the names on calendar rows. */
	const everyone = $derived([...people, ...(data.home?.shared?.people ?? [])]);
	const memberName = (id: string) => everyone.find((person) => person.id === id)?.name ?? '';
	const crest = $derived(data.branding?.logo_url);
	const background = $derived(data.home.event_background);
	const canReply = (event: PortalEvent) => !event.cancelled && event.blocked !== 'not_invited' && Date.parse(event.start) > Date.now() && (event.status === 'selected' || event.status === 'present' || !event.deadline || Date.parse(event.deadline) >= Date.now());
	const going = (event: PortalEvent) => event.status === 'present' || event.status === 'selected';
	/**
	 * The cards on top of Home: one per coming event that someone still has to answer for (or is going to), soonest first. A card lists everyone
	 * in the family who is linked to that event, whatever they answered; a person counts for a card at most once, so each family member appears
	 * on their own next event. Someone who cannot sign up yet (an open requirement) still gets their next card, with the reason: an incentive to fix it.
	 */
	const nextEvents = $derived.by(() => {
		const byEvent = new Map<string, PortalEvent[]>();
		for (const row of events) {
			if (Date.parse(row.start) <= Date.now() || row.cancelled) continue;
			byEvent.set(row.event_id, [...(byEvent.get(row.event_id) ?? []), row]);
		}
		const shown = new Set<string>();
		const cards: PortalEvent[][] = [];
		for (const rows of byEvent.values()) {
			const wanting = rows.filter((row) => !shown.has(row.member_id) && (going(row) || ['no_response', 'maybe'].includes(row.status)));
			if (!wanting.length) continue;
			cards.push(rows);
			for (const row of wanting) shown.add(row.member_id);
		}
		return cards;
	});
	const needsReply = $derived(events.filter((event) => ['no_response', 'maybe'].includes(event.status) && canReply(event) && !nextEvents.some((rows) => rows.some((row) => row.id === event.id))));
	const upcomingTwoWeeks = $derived.by(() => {
		const now = new Date();
		const end = new Date(now);
		end.setDate(end.getDate() + 14);
		const seen = new Set(nextEvents.map(([event]) => event.event_id));
		return events.filter((event) => {
			const start = new Date(event.start);
			if (event.cancelled || start <= now || start >= end || seen.has(event.event_id)) return false;
			seen.add(event.event_id);
			return true;
		});
	});

	/** What "Next 14 days" lists: the family's games and practices, plus the officiating duties someone signed up for or was assigned (open invitations have their own card). */
	const weekItems = $derived.by(() => {
		const items: { key: string; event: PortalEventDisplay; badges: { text: string; cls: string; status: string; who: string }[] }[] = upcomingTwoWeeks.map((event) => ({
			key: event.event_id,
			event,
			badges: events.filter((row) => row.event_id === event.event_id).map((row) => ({ text: `${people.length > 1 ? `${firstName(row.member_id)} · ` : ''}${t(statusLabelKey(row.status))}`, cls: statusStyle(row.status), status: row.status, who: firstName(row.member_id) }))
		}));
		const now = new Date();
		const end = new Date(now);
		end.setDate(end.getDate() + 14);
		for (const duty of coaching) {
			const start = new Date(duty.start);
			if (duty.cancelled || start <= now || start >= end || nextEvents.some(([row]) => row.event_id === duty.event_id)) continue;
			let item = items.find((entry) => entry.key === duty.event_id);
			if (!item) items.push((item = { key: duty.event_id, event: duty, badges: [] }));
			item.badges.push({ text: `${people.length > 1 ? `${firstName(duty.member_id)} · ` : ''}${duty.role}`, cls: 'border-line bg-subhead text-ink', status: 'duty', who: firstName(duty.member_id) });
		}
		for (const offer of offers) {
			if (offer.status !== 'signed_up' && offer.status !== 'assigned') continue;
			const start = new Date(offer.start);
			if (offer.cancelled || start <= now || start >= end) continue;
			items.push({ key: `duty-${offer.event_id}-${offer.member_id}`, event: offer, badges: [{ text: `${people.length > 1 ? `${firstName(offer.member_id)} · ` : ''}${t(`portal.crew_${offer.role}`)} · ${t(`portal.week_duty_${offer.status}`)}`, cls: 'border-line bg-subhead text-ink', status: 'duty', who: firstName(offer.member_id) }] });
		}
		return items.sort((a, b) => Date.parse(a.event.start) - Date.parse(b.event.start));
	});

	const rosterStatus = {
		going: { code: 'present', icon: Check },
		maybe: { code: 'maybe', icon: CircleQuestionMark },
		waiting: { code: 'no_response', icon: Clock },
		out: { code: 'absent', icon: X }
	} as const;
	/** The roster arrives ordered by position, so players of one position sit together. */
	const rosterGroups = $derived.by(() => {
		const groups: { key: string; name: string; players: NonNullable<EventExtras['roster']> }[] = [];
		for (const player of extras?.roster ?? []) {
			// Extras play a position on their own team and slot in with it; only those without any position fall under "Invited players".
			const key = player.position ?? (player.extra ? '\0invited' : '\0other');
			const last = groups[groups.length - 1];
			if (last && last.key === key) last.players.push(player);
			else groups.push({ key, name: player.position ?? t(player.extra ? 'portal.roster_invited' : 'portal.roster_no_position'), players: [player] });
		}
		return groups;
	});

	const monthKey = $derived(dateKey(month).slice(0, 7));
	const offers = $derived((data.home.officiating ?? []).filter((offer) => !selected || offer.member_id === selected));
	const coaching = $derived((data.home.coaching ?? []).filter((duty) => !selected || duty.member_id === selected));
	const shared = $derived((data.home.shared?.events ?? []).filter((row) => !selected || row.member_id === selected));
	const officiatingInvites = $derived(offers.filter((offer) => offer.status === 'invited' && offer.signup_open));
	function calendarEntries(rows: PortalEvent[], opportunities: OfficiatingOpportunity[], duties: CoachingDuty[], others: SharedEvent[]) {
		const grouped = new Map<string, CalendarEntry>();
		const groupFor = (event: PortalEventDisplay) => {
			let group = grouped.get(event.event_id);
			if (!group) {
				group = { event, attendance: [], officiating: [], coaching: [], shared: [] };
				grouped.set(event.event_id, group);
			}
			return group;
		};
		for (const row of rows) groupFor(row).attendance.push(row);
		for (const offer of opportunities) groupFor(offer).officiating.push(offer);
		for (const duty of duties) groupFor(duty).coaching.push(duty);
		for (const row of others) groupFor(row).shared.push(row);
		return [...grouped.values()].sort((a, b) => Date.parse(a.event.start) - Date.parse(b.event.start));
	}
	const calendar = $derived(calendarEntries(events, offers, coaching, shared));
	// The phone list can be narrowed to games, practices or the duties the family was asked to do.
	let kindFilter = $state('all');
	const listEntries = $derived(calendar.filter(({ event, officiating }) => kindFilter === 'all' || (kindFilter === 'crew' ? officiating.length > 0 : event.kind === kindFilter)));
	const eventDays = $derived.by(() => {
		const days = new Map<string, string[]>();
		for (const { event } of calendar) {
			const key = dateKey(new Date(event.start));
			const kinds = days.get(key) ?? [];
			if (!kinds.includes(event.kind)) kinds.push(event.kind);
			days.set(key, kinds);
		}
		return days;
	});
	const kindsPresent = $derived([...new Set(calendar.map(({ event }) => event.kind))]);
	const agenda = $derived(calendar.filter(({ event, officiating }) => {
		if (crewOnly) return officiating.length > 0;
		const key = dateKey(new Date(event.start));
		return pickedDay ? key === pickedDay : key.startsWith(monthKey);
	}));
	const detail = $derived.by(() => {
		const id = page.url.searchParams.get('event');
		if (!id) return undefined;
		return calendarEntries(
			data.home.events.filter((event) => event.event_id === id),
			(data.home.officiating ?? []).filter((offer) => offer.event_id === id),
			(data.home.coaching ?? []).filter((duty) => duty.event_id === id),
			(data.home.shared?.events ?? []).filter((row) => row.event_id === id)
		)[0];
	});
	const offerKey = (offer: OfficiatingOpportunity) => `${offer.event_id}-${offer.role}-${offer.member_id}`;

	const profiles = $derived(new Map((data.profile ?? []).map((person) => [person.id, person])));
	const teamsOf = (id: string) => (profiles.get(id)?.teams ?? []).map((team) => `${team.name}${team.jersey_number !== null ? ` · #${team.jersey_number}` : ''}`).join(', ');
	const firstName = (id: string) => everyone.find((person) => person.id === id)?.first_name || memberName(id);
	const filteredFees = $derived(data.home.fees.filter((fee) => !selected || fee.member_id === selected));
	const openFees = $derived(filteredFees.filter((fee) => Number(fee.balance) > 0));
	const filteredForms = $derived(data.home.forms.filter((form) => !selected || form.member_id === selected));
	// Money that is still owed, shown on its own card at the top of Home: charge invoices (a fine, a late fee) not yet paid, and open registration balances.
	const openCharges = $derived((data.home.charges ?? []).filter((charge) => charge.status !== 'paid' && (!selected || charge.member_id === selected)));
	const overdueCharges = $derived(openCharges.filter((charge) => charge.status === 'overdue').length);
	const openInvoiceTotal = $derived(openCharges.reduce((sum, charge) => sum + Number(charge.due), 0) + openFees.reduce((sum, fee) => sum + Number(fee.next_installment?.remaining ?? fee.balance), 0));
	const hasOpenInvoices = $derived(openCharges.length > 0 || openFees.length > 0);
	const calendarLabel = $derived(people.length > 1 ? t('portal.calendar') : t('shell.nav.calendar'));
	async function toggleFollow(eventId: string, on: boolean) {
		const result = await api<FollowState>(on ? 'PUT' : 'DELETE', `/portal/events/${eventId}/follow`);
		if (result.ok && result.data && extras) extras = { ...extras, follow: result.data };
		await invalidateAll();
	}
	// Everything still owed: registration balances plus open invoices (charges, tournament fees, shop orders): the same sum as the Home card.
	const totalOpen = $derived(filteredFees.reduce((sum, fee) => sum + Number(fee.balance), 0) + openCharges.reduce((sum, charge) => sum + Number(charge.due), 0));
	const totalPaid = $derived(filteredFees.reduce((sum, fee) => sum + Number(fee.paid), 0));
	const nextDue = $derived(
		filteredFees
			.map((fee) => fee.next_installment)
			.filter((next): next is NonNullable<typeof next> => !!next)
			.sort((a, b) => a.due_date.localeCompare(b.due_date))[0] ?? null
	);
	// The Me tab is the same overview on every width: details first, with a link on to the profile and the other pages.
	$effect(() => {
		if (tab === 'forms') void goto('/member/forms', { replaceState: true });
	});
	const openTasks = $derived<OpenTask[]>(data.home?.tasks ?? []);
	const hasAttention = $derived(!!(needsReply.length || filteredForms.length || officiatingInvites.length || openTasks.length));
	const attentionCount = $derived(needsReply.length + filteredForms.length + officiatingInvites.length + openTasks.length);
	// The four shortcuts on the phone Home: how many answers, documents, payments and forms are waiting.
	const homeCounts = $derived({
		replies: events.filter((event) => ['no_response', 'maybe'].includes(event.status) && canReply(event)).length + officiatingInvites.length,
		documents: (data.overview?.memberships ?? []).filter((row) => !selected || row.member_id === selected).reduce((sum, row) => sum + row.requirements.filter((item) => ['missing', 'expired', 'declined', 'requested'].includes(item.state)).length, 0),
		payments: openFees.length + openCharges.length,
		forms: filteredForms.length
	});
	const viewLink = (v: string) => `/member?tab=calendar&view=${v}`;
	const calendarLink = $derived(crewOnly ? '/member?tab=calendar&crew=1' : viewLink(view));
	const eventLink = (id: string) => tab === 'calendar' ? `${calendarLink}&event=${id}` : `/member?event=${id}`;

	// The event drawer's line-up, tasks and attachments: read when it opens.
	let extras = $state<EventExtras | null>(null);
	let timelineOpen = $state(false);
	const detailId = $derived(detail?.event.event_id ?? '');
	async function loadExtras(id: string) {
		const result = await api<EventExtras>('GET', `/portal/events/${id}`);
		if (result.ok && result.data && detailId === id) extras = result.data;
	}
	$effect(() => {
		const id = detailId;
		extras = null;
		timelineOpen = false;
		if (id) void loadExtras(id);
	});
	async function claim(eventId: string, taskId: string, take: boolean) {
		if (busy) return;
		busy = taskId;
		errors[taskId] = '';
		try {
			const result = await api<PortalTask>(take ? 'POST' : 'DELETE', `/portal/events/${eventId}/tasks/${taskId}/claim`);
			if (result.ok) await Promise.all([loadExtras(eventId), invalidateAll()]);
			else errors[taskId] = result.message ?? t('common.error.generic');
		} finally {
			busy = '';
		}
	}
	const sizeText = (bytes: number) => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);

	// The phone header is the board's: "Hi Bernard" with the short date above it, "Agenda", "News" ...; tablets and desktops keep the longer titles.
	const shortDay = (date: Date) => new Intl.DateTimeFormat(getLang(), { weekday: 'short', day: 'numeric', month: 'short' }).format(date);
	const headerTitle = $derived(phone ? (tab === 'home' ? t('portal.hi', { name: viewer?.first_name || viewer?.name || '' }) : tab === 'calendar' ? t('portal.agenda') : tab === 'payments' ? t('portal.tile_payments') : title) : title);
	const headerContext = $derived(tab === 'home' ? (phone ? shortDay(new Date()) : formatLongDay(new Date())) : undefined);
	const chipOptions = $derived(people.map((person) => ({ id: person.id, name: person.name, short: person.first_name || person.name, photo: person.photo_url })));
	usePageHeader(() => ({ title: headerTitle, context: headerContext, actions: pageActions }));

	async function reply(event: PortalEvent, status: string, note: string): Promise<boolean> {
		if (busy) return false;
		busy = event.id;
		errors[event.id] = '';
		try {
			const result = await api<PortalEvent>('POST', `/portal/attendance/${event.id}`, { body: { status, note } });
			if (result.ok) {
				await invalidateAll();
				return true;
			}
			errors[event.id] = result.code === 'late_installment' ? t('portal.late') : (result.fields.note ?? result.message ?? t('common.error.generic'));
			return false;
		} finally {
			busy = '';
		}
	}
	async function officiate(offer: OfficiatingOpportunity, available: boolean) {
		if (busy) return;
		const key = offerKey(offer);
		busy = key;
		errors[key] = '';
		try {
			const result = await api('POST', `/portal/officiating/${offer.event_id}/${offer.role}`, { body: { member_id: offer.member_id, available } });
			if (result.ok) await invalidateAll();
			else errors[key] = result.message ?? t('common.error.generic');
		} finally {
			busy = '';
		}
	}

</script>

<svelte:head><title>{pageTitle(title)}</title></svelte:head>

{#snippet peoplePicker()}
	<div class="hidden md:block"><PersonFilter {people} bind:selected viewer={data.home.viewer} /></div>
{/snippet}

<!-- What the header carries: the desktop buttons as before, and on a phone the person chip (everyone / one child) on the pages that show a family's data. -->
{#snippet pageActions()}
	{#if tab === 'home' && people.length > 1}{@render headerPeople()}{/if}
	{#if tab === 'calendar'}{@render calendarActions()}{/if}
	{#if people.length > 1 && ['home', 'calendar'].includes(tab)}<div class="md:hidden"><HeaderChip options={chipOptions} bind:value={selected} allLabel={t('portal.everyone')} /></div>{/if}
{/snippet}

{#snippet rsvp(event: PortalEvent, quick = false, dark = false, seg = false)}
	<ReplyRow {event} name={seg && people.length > 1 ? firstName(event.member_id) : memberName(event.member_id)} photo={people.find((person) => person.id === event.member_id)?.photo_url} canReply={canReply(event)} {quick} {dark} {seg} busy={busy === event.id} error={errors[event.id] ?? ''} onreply={(status, note) => reply(event, status, note)} />
{/snippet}

{#snippet officiating(offer: OfficiatingOpportunity)}
	<OfficiatingRow {offer} name={memberName(offer.member_id)} photo={people.find((person) => person.id === offer.member_id)?.photo_url} busy={!!busy} error={errors[offerKey(offer)] ?? ''} onreply={(available) => officiate(offer, available)} />
{/snippet}


{#snippet payments()}
	<div class="grid gap-3 md:grid-cols-3">
		<div class="card p-4"><span class="font-mono text-[11px] tracking-[.14em] text-muted uppercase">{t('portal.pay_open')}</span><p class="mt-1 font-display text-3xl leading-none font-extrabold text-ink tabular-nums">{money(String(totalOpen))}</p><p class="mt-1 text-xs text-muted">{t('portal.pay_across', { n: filteredFees.length + openCharges.length })}</p></div>
		<div class="card p-4"><span class="font-mono text-[11px] tracking-[.14em] text-muted uppercase">{t('portal.pay_next')}</span>{#if nextDue}<p class="mt-1 font-display text-3xl leading-none font-extrabold text-ink">{day(nextDue.due_date)}</p><p class="mt-1 text-xs {nextDue.late ? 'text-danger' : 'text-muted'}">{money(nextDue.remaining)}</p>{:else}<p class="mt-1 font-display text-3xl leading-none font-extrabold text-ink">–</p>{/if}</div>
		<div class="card p-4"><span class="font-mono text-[11px] tracking-[.14em] text-muted uppercase">{t('portal.pay_paid')}</span><p class="mt-1 font-display text-3xl leading-none font-extrabold text-ink tabular-nums">{money(String(totalPaid))}</p></div>
	</div>

	<section class="card" aria-labelledby="fees-title">
		<div class="card-h"><Wallet size={17} aria-hidden="true" /><h2 id="fees-title">{t('portal.pay_fees')}</h2></div>
		<div class="divide-y divide-rule">
			{#each filteredFees as fee (`${fee.member_id}-${fee.season}`)}
				{@const paid = Number(fee.paid)}
				{@const total = paid + Number(fee.balance)}
				<div class="flex gap-3 px-4 py-4">
					<ClubCrest name={memberName(fee.member_id)} logoUrl={people.find((person) => person.id === fee.member_id)?.photo_url} size={36} />
					<div class="grid min-w-0 flex-1 gap-2">
						<div class="flex items-center gap-2"><p class="min-w-0 flex-1 font-semibold text-ink">{memberName(fee.member_id)} · {fee.season}</p><span class="badge badge-sm {Number(fee.balance) > 0 ? 'badge-warn' : 'badge-success'}">{Number(fee.balance) > 0 ? t('portal.fee_open', { amount: money(fee.balance) }) : t('portal.fee_paid')}</span></div>
						<div class="h-2 overflow-hidden rounded-full bg-subhead" role="progressbar" aria-valuenow={total > 0 ? Math.round((paid / total) * 100) : 100} aria-valuemin="0" aria-valuemax="100"><div class="h-full rounded-full bg-club" style="width: {total > 0 ? Math.min(100, (paid / total) * 100) : 100}%"></div></div>
						<p class="text-xs text-muted">{t('portal.fee', { paid: money(fee.paid), balance: money(fee.balance) })}</p>
						{#if fee.next_installment}<p class="text-xs {fee.next_installment.late ? 'font-semibold text-danger' : 'text-muted'}">{t(fee.next_installment.late ? 'portal.installment_late' : 'portal.installment_next', { date: day(fee.next_installment.due_date), amount: money(fee.next_installment.remaining) })}</p>{/if}
					</div>
				</div>
			{:else}
				<p class="px-4 py-3 text-sm text-muted">{t('portal.no_payments')}</p>
			{/each}
		</div>
	</section>

	{#if (data.home.charges ?? []).length}
		<section class="card" aria-labelledby="charges-title">
			<div class="card-h"><FileText size={17} aria-hidden="true" /><h2 id="charges-title">{t('portal.charges')}</h2></div>
			<div class="divide-y divide-rule">
				{#each (data.home.charges ?? []).filter((c) => !selected || c.member_id === selected) as charge (charge.id)}
					<div class="flex flex-wrap items-center gap-3 px-4 py-3">
						<div class="min-w-0 flex-1">
							<p class="font-semibold text-ink">{charge.summary}</p>
							<p class="text-xs text-muted">{charge.number}{people.length > 1 ? ` · ${memberName(charge.member_id)}` : ''}{charge.due_date ? ` · ${t('portal.due_by', { when: day(charge.due_date) })}` : ''}</p>
						</div>
						<span class="badge badge-sm {charge.status === 'paid' ? 'badge-success' : charge.status === 'overdue' ? 'badge-error' : 'badge-warn'}">{charge.status === 'paid' ? t('portal.charge_paid') : charge.status === 'overdue' ? t('portal.charge_overdue') : t('portal.fee_open', { amount: money(charge.due) })}</span>
						<a class="btn btn-outline btn-sm md:h-8" href="/api/v1/portal/charges/{charge.id}.pdf" download="{charge.number}.pdf" target="_blank" rel="noreferrer" aria-label={t('portal.invoice', { number: charge.number })}>PDF</a>
					</div>
				{/each}
			</div>
		</section>
	{/if}

	{#if data.home.invoices.length || (data.home.payments ?? []).length}
		<section class="card" aria-labelledby="invoices-title">
			<div class="card-h"><FileText size={17} aria-hidden="true" /><h2 id="invoices-title">{t('portal.pay_invoices')}</h2></div>
			<div class="divide-y divide-rule">
				{#each data.home.invoices as invoice (invoice.id)}
					<a class="flex min-h-12 items-center gap-3 px-4 py-2 hover:bg-subhead" href="/api/v1/portal/invoices/{invoice.id}.pdf" download="{invoice.number}.pdf" target="_blank" rel="noreferrer"><FileText size={18} class="shrink-0 text-muted" aria-hidden="true" /><span class="min-w-0 flex-1 font-semibold text-ink">{t('portal.invoice', { number: invoice.number })}{#if invoice.due}<span class="block text-xs font-normal text-muted">{t('portal.due_by', { when: day(invoice.due) })}</span>{/if}</span><span class="btn btn-outline btn-sm md:h-8">PDF</span></a>
				{/each}
				{#each (data.home.payments ?? []).filter((payment) => !selected || payment.member_id === selected) as payment (payment.id)}
					<div class="flex min-h-12 items-center gap-3 px-4 py-2"><Wallet size={18} class="shrink-0 text-ok" aria-hidden="true" /><span class="min-w-0 flex-1"><span class="block font-semibold text-ink">{t('portal.payment_received')}</span><span class="block text-xs text-muted">{memberName(payment.member_id)} · {payment.season} · {formatDateTime(payment.paid_at)}</span></span><b class="font-mono text-ink">{money(payment.amount)}</b></div>
				{/each}
			</div>
		</section>
	{/if}

	{#if data.home.payment_instructions}
		<section class="card card-body border-info-border bg-info-bg" aria-labelledby="how-title">
			<h2 id="how-title" class="card-title text-info-text"><Info size={16} aria-hidden="true" />{t('portal.pay_how')}</h2>
			<p class="text-sm whitespace-pre-line text-ink">{data.home.payment_instructions}</p>
		</section>
	{/if}
{/snippet}


{#snippet viewSwitch()}
	<div class="flex gap-1" role="group" aria-label={t('portal.calendar_view')}>
		{#each VIEWS as v (v)}
			<a class="btn {view === v ? '' : 'btn-outline'}" href={viewLink(v)} aria-current={view === v ? 'page' : undefined}>{t(`portal.view_${v}`)}</a>
		{/each}
	</div>
{/snippet}

{#snippet calendarActions()}
	<div class="hidden items-center gap-2 md:flex">
		{@render viewSwitch()}
		<CalendarSync />
	</div>
{/snippet}

{#snippet scoreMark(entry: CalendarEntry)}
	{#if entry.event.score_for != null && entry.event.score_against != null}
		<span class="shrink-0 px-2 font-display text-3xl leading-none font-extrabold tabular-nums {entry.event.score_for > entry.event.score_against ? 'text-ok-text' : entry.event.score_for < entry.event.score_against ? 'text-danger' : 'text-ink'}" aria-label={scoreLine(entry.event.score_for, entry.event.score_against, entry.event.is_home, ' – ')}>{scoreLine(entry.event.score_for, entry.event.score_against, entry.event.is_home)}</span>
	{/if}
{/snippet}

{#snippet staffLine(duty: CoachingDuty)}
	<p class="flex min-h-9 items-center justify-between gap-3 py-1 text-sm"><span class="min-w-0 truncate font-semibold">{memberName(duty.member_id)}</span><span class="badge badge-sm badge-outline">{duty.role}</span></p>
{/snippet}

{#snippet sharedLine(row: SharedEvent)}
	<p class="flex min-h-9 items-center justify-between gap-3 py-1 text-sm text-muted"><span class="min-w-0 truncate">{memberName(row.member_id)}</span><span class="badge badge-sm badge-outline">{row.role ?? t(statusLabelKey(row.status ?? ''))}</span></p>
{/snippet}

{#snippet replyStack(entry: CalendarEntry)}
	{#each entry.coaching as duty (duty.member_id)}{@render staffLine(duty)}{/each}
	{#each entry.attendance as row (row.id)}{@render rsvp(row, true)}{/each}
	{#each entry.officiating as offer (offerKey(offer))}{@render officiating(offer)}{/each}
	{#each entry.shared as row (row.member_id)}{@render sharedLine(row)}{/each}
{/snippet}

{#snippet eventRow(entry: CalendarEntry, tile = true)}
	{@const event = entry.event}
	<div class="@container"><div class="relative grid gap-x-4 gap-y-1 border-l-4 py-2 pr-3 pl-3 hover:bg-subhead @2xl:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] @2xl:items-center {kindStyle(event.kind).bar}">
		<div class="flex min-w-0 items-center gap-3">
			{#if tile}<PortalEventDate start={event.start} compact />{:else}<span class="w-12 shrink-0 font-mono text-xs text-muted">{formatTime(event.start)}</span>{/if}
			<a class="min-w-0 flex-1 after:absolute after:inset-0 hover:text-brand focus:outline-none" href={eventLink(event.event_id)} data-sveltekit-reset="false">
				<span class="block font-semibold text-ink">{event.title}</span>
				<span class="block truncate text-xs text-muted">{#if event.gathering}{t('portal.meet_time', { time: formatTime(event.gathering) })} · {t('portal.start_time', { time: formatTime(event.start) })}{:else}{tile ? formatTime(event.start) : ''}{/if}{(event.gathering || tile) && event.location ? ' · ' : ''}{event.location}</span>
			</a>
			{@render scoreMark(entry)}
		</div>
		<!-- The card as a whole opens the event; the answers sit above that click area and stay clickable. -->
		<div class="pointer-events-none relative z-[1] min-w-0 divide-y divide-rule pl-[3.75rem] @2xl:pl-0 [&_a]:pointer-events-auto [&_button]:pointer-events-auto [&_form]:pointer-events-auto">{@render replyStack(entry)}</div>
	</div></div>
{/snippet}

{#snippet headerPeople()}
	<div class="hidden xl:block"><PersonFilter {people} bind:selected viewer={data.home?.viewer} compact /></div>
{/snippet}

{#snippet week()}
	{#if weekItems.length}
		<section class="card card-body" aria-label={t('portal.next_fourteen_days')}>
			<h2 class="card-title"><CalendarDays size={16} aria-hidden="true" />{t('portal.next_fourteen_days')}<a class="link ml-auto text-sm font-semibold" href="/member?tab=calendar">{calendarLabel} →</a></h2>
			<div class="divide-y divide-rule">
				{#each weekItems as { key, event, badges } (key)}
					<a class="flex items-center gap-3 border-l-4 py-2 pr-1 pl-3 hover:bg-subhead {kindStyle(event.kind).bar}" href={eventLink(event.event_id)} data-sveltekit-reset="false">
						<PortalEventDate start={event.start} compact />
						<span class="min-w-0 flex-1"><span class="block font-semibold text-ink">{event.title}</span><span class="block text-xs text-muted">{formatTime(event.start)}{event.location ? ' · ' + event.location : ''}</span></span>
						<span class="flex flex-wrap justify-end gap-1">
							{#each badges as badge, i (i)}
								<span class="badge badge-sm border {badge.cls}">{badge.text}</span>
							{/each}
						</span>
						<ChevronRight size={16} class="shrink-0 text-muted" aria-hidden="true" />
					</a>
				{/each}
			</div>
		</section>
	{/if}
{/snippet}

{#snippet openInvoices()}
	<section class="card card-body gap-2 border-l-4 {overdueCharges ? 'border-l-danger' : 'border-l-warn'}" aria-labelledby="open-invoices-title">
		<h2 id="open-invoices-title" class="card-title"><Wallet size={16} aria-hidden="true" />{t('portal.open_invoices')}<span class="ml-auto font-display text-2xl leading-none font-extrabold tabular-nums {overdueCharges ? 'text-danger' : 'text-ink'}">{money(String(openInvoiceTotal))}</span></h2>
		<div class="divide-y divide-rule">
			{#each openCharges as charge (charge.id)}
				<div class="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
					<div class="min-w-0 flex-1">
						<p class="font-semibold text-ink">{charge.summary}</p>
						<p class="text-xs {charge.status === 'overdue' ? 'font-semibold text-danger' : 'text-muted'}">{charge.number}{people.length > 1 ? ` · ${memberName(charge.member_id)}` : ''}{charge.due_date ? ` · ${charge.status === 'overdue' ? t('portal.charge_overdue') + ' · ' : ''}${t('portal.due_by', { when: day(charge.due_date) })}` : ''}</p>
					</div>
					<span class="shrink-0 font-semibold tabular-nums">{money(charge.due)}</span>
					<a class="btn btn-outline btn-sm min-h-11 shrink-0 md:h-8 md:min-h-0" href="/api/v1/portal/charges/{charge.id}.pdf" download="{charge.number}.pdf" target="_blank" rel="noreferrer" aria-label={t('portal.invoice', { number: charge.number })}>PDF</a>
				</div>
			{/each}
			{#each openFees as fee (`${fee.member_id}-${fee.season}`)}
				<a class="flex min-h-11 items-center gap-2 py-2 hover:text-brand" href="/member?tab=payments">
					<Wallet size={18} class="shrink-0 text-muted" aria-hidden="true" />
					<span class="min-w-0 flex-1"><span class="block font-semibold">{t(fee.next_installment ? 'portal.membership_installment' : 'portal.payments')}</span><span class="block text-xs {fee.next_installment?.late ? 'text-danger' : 'text-muted'}">{memberName(fee.member_id)}{fee.next_installment ? ' · ' + t('portal.due_by', { when: day(fee.next_installment.due_date) }) : ' · ' + fee.season}</span></span>
					<span class="shrink-0 font-semibold">{money(fee.next_installment?.remaining ?? fee.balance)}</span>
				</a>
			{/each}
		</div>
		<a class="link-more self-end" href="/member?tab=payments">{t('portal.pay_how')} →</a>
	</section>
{/snippet}

{#snippet attention()}
	<section class="card card-body">
		<h2 class="card-title"><ClipboardList size={16} aria-hidden="true" />{t('portal.attention')}<span class="badge badge-sm badge-error ml-auto">{attentionCount}</span></h2>
		<div class="divide-y divide-rule">
			{#each openTasks.slice(0, 4) as task (task.id)}
				<div class="flex min-h-11 items-center gap-2 py-2">
					<ListChecks size={18} class="shrink-0 text-muted" aria-hidden="true" />
					<a class="min-w-0 flex-1 hover:text-brand" href={eventLink(task.event_id)} data-sveltekit-reset="false"><span class="block font-semibold">{task.title}</span><span class="block truncate text-xs text-muted">{task.event_title} · {formatDateTime(task.start)}</span></a>
					<button type="button" class="btn btn-sm btn-primary shrink-0 min-h-11 md:h-8 md:min-h-0" disabled={!!busy} onclick={() => claim(task.event_id, task.id, true)}>{t('portal.duty_volunteer')}</button>
				</div>
			{/each}
			{#each officiatingInvites.slice(0, 4) as offer (offerKey(offer))}
				<a class="flex min-h-11 items-center gap-2 py-2 hover:text-brand" href={eventLink(offer.event_id)} data-sveltekit-reset="false">
					<Whistle size={18} class="shrink-0 text-muted" aria-hidden="true" />
					<span class="min-w-0 flex-1"><span class="block font-semibold">{offer.title}</span><span class="block text-xs text-muted">{t(`portal.crew_${offer.role}`)} · {memberName(offer.member_id)} · {formatDateTime(offer.start)}</span></span>
					<span class="badge badge-warn">{t('portal.reply')}</span>
				</a>
			{/each}
			{#each needsReply.slice(0, 4) as event (event.id)}
				<a class="flex min-h-11 items-center gap-2 py-2 hover:text-brand" href={eventLink(event.event_id)} data-sveltekit-reset="false">
					<CalendarDays size={18} class="shrink-0 text-muted" aria-hidden="true" />
					<span class="min-w-0 flex-1"><span class="block font-semibold">{event.title}</span><span class="block text-xs text-muted">{formatDateTime(event.start)} · {memberName(event.member_id)}</span></span>
					<span class="badge badge-warn">{t('portal.reply')}</span>
				</a>
			{/each}
			
			{#each filteredForms as form (`${form.id}-${form.member_id}`)}
				<a class="flex min-h-11 items-center gap-2 py-2 hover:text-brand" href="/member/forms?fill={form.id}.{form.member_id}">
					<ClipboardList size={18} class="shrink-0 text-muted" aria-hidden="true" />
					<span class="min-w-0 flex-1"><span class="block font-semibold">{form.title}</span><span class="block text-xs text-muted">{memberName(form.member_id)}{form.closes_at ? ' · ' + t('pubform.closes', { date: formatDateTime(form.closes_at) }) : ''}</span></span>
					<span class="badge badge-warn">{t('portal.forms')}</span>
				</a>
			{/each}
		</div>
		{#if officiatingInvites.length > 4 || needsReply.length > 4}
			<div class="flex flex-wrap justify-end gap-x-4 border-t border-rule pt-1">
				{#if officiatingInvites.length > 4}<a class="link-more" href="/member?tab=calendar&view=list">{t('portal.crew_title')} →</a>{/if}
				{#if needsReply.length > 4}<a class="link-more" href="/member?tab=calendar">{calendarLabel} →</a>{/if}
			</div>
		{/if}
	</section>
{/snippet}

{#snippet family()}
	{#if people.length > 1}
		<section class="card card-body">
			<h2 class="card-title"><UsersRound size={16} aria-hidden="true" />{t('portal.family')}<a class="link ml-auto text-sm font-semibold" href="/member/profile">{t('portal.profile')} →</a></h2>
			<ul class="grid gap-3">
				{#each people.filter((person) => person.id !== data.home.viewer) as person (person.id)}
					{@const open = data.home.fees.filter((fee) => fee.member_id === person.id).reduce((sum, fee) => sum + Number(fee.balance), 0)}
					<li class="flex items-center gap-3">
						<ClubCrest name={person.name} logoUrl={person.photo_url} size={36} />
						<span class="min-w-0 flex-1"><span class="block truncate font-semibold text-ink">{person.name}</span>{#if teamsOf(person.id)}<span class="block truncate text-xs text-muted">{teamsOf(person.id)}</span>{/if}</span>
						{#if data.home.fees.some((fee) => fee.member_id === person.id)}
							<span class="badge badge-sm {open > 0 ? 'badge-warn' : 'badge-success'}">{open > 0 ? t('portal.fee_open', { amount: money(open) }) : t('portal.fee_paid')}</span>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{/if}
{/snippet}

{#snippet sponsorLogo(sponsor: { id: string; name: string; url?: string | null; logo_url?: string | null }, hidden = false)}
	{#snippet logo()}
		{#if sponsor.logo_url}<img class="h-12 w-full object-contain" src={sponsor.logo_url} alt={hidden ? '' : sponsor.name} loading="lazy" />{:else}<span class="line-clamp-2 text-center text-xs leading-tight font-semibold text-neutral-600">{sponsor.name}</span>{/if}
	{/snippet}
	{#if sponsor.url && /^https?:\/\//i.test(sponsor.url)}<a class="grid size-full place-items-center p-2 hover:bg-black/5" href={sponsor.url} target="_blank" rel="noopener noreferrer" tabindex={hidden ? -1 : undefined}>{@render logo()}</a>{:else}<div class="grid size-full place-items-center p-2">{@render logo()}</div>{/if}
{/snippet}

{#snippet followingLive()}
	<FollowedGames games={data.followed ?? []} crest={data.branding?.logo_url} clubName={data.branding?.name ?? ''} {background} show="live" />
{/snippet}

{#snippet followingRest()}
	<FollowedGames games={data.followed ?? []} crest={data.branding?.logo_url} clubName={data.branding?.name ?? ''} {background} show="rest" />
{/snippet}

{#snippet following()}
	<FollowedGames games={data.followed ?? []} crest={data.branding?.logo_url} clubName={data.branding?.name ?? ''} {background} />
{/snippet}

{#snippet sponsors()}
	{#if data.home.sponsors?.length}
		{@const all = data.home.sponsors}
		<section class="grid min-w-0 gap-3 max-md:mt-6">
			<h2 class="px-0.5 font-display text-xl font-extrabold tracking-[.02em] text-ink uppercase">{t('portal.partners')}</h2>
			<!-- Phones: every sponsor scrolls past in a loop (pauses on touch/hover; plain swipeable row when motion is reduced). -->
			<div class="sponsor-carousel -mx-3 overflow-x-auto md:hidden" aria-label={t('sponsors.title')} role="group">
				<ul class="sponsor-track flex w-max gap-2 px-3" style="--sponsor-duration: {Math.max(all.length * 4, 16)}s">
					{#each all as sponsor (sponsor.id)}
						<li class="card bg-white! h-16 w-28 shrink-0 overflow-hidden">{@render sponsorLogo(sponsor)}</li>
					{/each}
					{#each all as sponsor (sponsor.id)}
						<li class="card bg-white! sponsor-dup h-16 w-28 shrink-0 overflow-hidden" aria-hidden="true">{@render sponsorLogo(sponsor, true)}</li>
					{/each}
				</ul>
			</div>
			<ul class="hidden grid-cols-3 gap-2 md:grid" aria-label={t('sponsors.title')}>
				{#each all as sponsor (sponsor.id)}
					<li class="card bg-white! h-16 overflow-hidden">{@render sponsorLogo(sponsor)}</li>
				{/each}
			</ul>
		</section>
	{/if}
{/snippet}

{#if tab === 'calendar'}
	{@render peoplePicker()}
	{#if view === 'month'}
		<div class="grid min-w-0 items-start gap-4 md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
			<div data-sticky-top class="grid gap-3 max-md:sticky max-md:top-[calc(4rem+env(safe-area-inset-top))] max-md:z-10 max-md:-mx-3 max-md:bg-paper max-md:px-3 max-md:pb-2">
				<MonthPicker bind:month bind:selected={pickedDay} events={eventDays} />
				<p class="flex flex-wrap gap-x-4 gap-y-1 px-1 text-xs text-muted max-md:hidden">{#each kindsPresent as kind (kind)}<span class="inline-flex items-center gap-1.5"><span class="size-2 rounded-full {kindStyle(kind).dot}"></span>{t(kindLabelKey(kind))}</span>{/each}</p>
			</div>
			<div class="md:hidden"><MobileAgenda entries={agenda} href={eventLink} people={everyone} {firstName} kind="all" switchHref={viewLink('list')} switchMonth={false} chips={false} past focusKey={`${month.getFullYear()}-${month.getMonth()}-${pickedDay}`} /></div>
			<section class="card card-body hidden min-w-0 md:block">
				<h2 class="card-title"><CalendarDays size={16} aria-hidden="true" />{pickedDay ? formatLongDay(new Date(`${pickedDay}T12:00:00`)) : t('portal.schedule')}</h2>
				<div class="divide-y divide-rule">
					{#each agenda as entry (entry.event.event_id)}{@render eventRow(entry)}{:else}<p class="py-2 text-sm text-muted">{t('portal.no_events')}</p>{/each}
				</div>
			</section>
		</div>
	{:else if view === 'week'}
		<section class="grid min-w-0 gap-3">
			<div class="flex flex-wrap items-center gap-2">
				<h2 class="card-title"><CalendarDays size={16} aria-hidden="true" />{formatLongDay(weekDays[0])} – {formatLongDay(weekDays[6])}</h2>
				<div class="ml-auto flex gap-1">
					<button type="button" class="btn btn-outline" onclick={() => (weekStart = mondayOf(new Date()))}>{t('portal.go_today')}</button>
					<button type="button" class="btn btn-outline btn-square" aria-label={t('portal.week_previous')} onclick={() => moveWeek(-1)}><ChevronRight size={16} class="rotate-180" aria-hidden="true" /></button>
					<button type="button" class="btn btn-outline btn-square" aria-label={t('portal.week_next')} onclick={() => moveWeek(1)}><ChevronRight size={16} aria-hidden="true" /></button>
				</div>
			</div>
			<div class="hidden lg:block"><PortalWeekGrid days={weekDays} entries={calendar} href={eventLink} {firstName} many={everyone.length > 1} /></div>
			<div class="card card-body divide-y divide-rule lg:hidden">
				{#each weekDays as day (dateKey(day))}
					{@const dayEntries = calendar.filter(({ event }) => dateKey(new Date(event.start)) === dateKey(day))}
					{#if dayEntries.length}
						<div class="pt-2 first:pt-0">
							<p class="font-display text-sm font-extrabold tracking-[.04em] uppercase {dateKey(day) === dateKey(new Date()) ? 'text-club-dark' : 'text-ink'}">{formatLongDay(day)}</p>
							{#each dayEntries as entry (entry.event.event_id)}{@render eventRow(entry, false)}{/each}
						</div>
					{/if}
				{:else}
					<p class="py-2 text-sm text-muted">{t('portal.no_events')}</p>
				{/each}
			</div>
		</section>
	{:else}
		<div class="md:hidden"><MobileAgenda entries={calendar} href={eventLink} people={everyone} {firstName} bind:kind={kindFilter} switchHref={viewLink('month')} past /></div>
		<div class="hidden md:block"><PortalAgenda entries={calendar} href={eventLink} replies={replyStack} score={scoreMark} /></div>
	{/if}
{:else if tab === 'news'}
	<News articles={data.home.news} />
{:else if tab === 'me'}
	<div class="mx-auto w-full max-w-2xl">
	<MeHub viewer={viewer} {people} email={data.auth.status === 'authenticated' ? data.auth.user.email : ''} counts={homeCounts} shop={data.home.shop_enabled} coach={!!data.me?.has_member_portal_role} />
	</div>
{:else if tab === 'documents'}
	{@render peoplePicker()}
	{#if data.overview}<RequirementsCard memberships={data.overview.memberships.filter((row) => phone || !selected || row.member_id === selected)} {people} />{/if}
{:else if tab === 'payments'}
	<div class="md:hidden"><MobilePayments home={data.home} {people} {memberName} /></div>
	<div class="hidden md:contents">
	{@render peoplePicker()}
	<div class="grid min-w-0 items-start gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
		<div class="grid min-w-0 content-start gap-4">{@render payments()}</div>
		<div class="hidden min-w-0 content-start gap-4 md:grid">
			{#if data.overview}<RequirementsCard memberships={data.overview.memberships.filter((row) => !selected || row.member_id === selected)} {people} />{/if}
		</div>
	</div>
	</div>
{:else}
	<div class="md:hidden">
		<MobileHome {people} {nextEvents} {background} crest={data.branding?.logo_url} counts={homeCounts} {weekItems} news={data.home.news} {eventLink} {firstName} {rsvp} following={followingRest} live={followingLive} />
		{@render sponsors()}
	</div>
	<div class="hidden md:contents">
	<FollowedGames games={data.followed ?? []} crest={data.branding?.logo_url} clubName={data.branding?.name ?? ''} {background} />
	<div class="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] xl:items-start xl:gap-5">
		<div class="grid min-w-0 grid-cols-1 content-start gap-4">
			<div class="xl:hidden">{@render peoplePicker()}</div>
			{#if hasOpenInvoices}{@render openInvoices()}{/if}
			<section class="grid min-w-0 grid-cols-1 gap-3" aria-label={t('portal.next_up')}>
				{#each nextEvents as rows (rows[0].event_id)}
					{@const event = rows[0]}
					<article class="card overflow-hidden">
						<div class="grid grid-cols-1 xl:grid-cols-[1.1fr_1fr]">
							<a class="flex" href={eventLink(event.event_id)} data-sveltekit-reset="false" aria-label={event.title}><EventHero {event} {background} {crest} /></a>
							<div class="grid content-center gap-1 border-t border-sidebar-hairline bg-sidebar-hairline px-4 py-3 text-sidebar-fg xl:border-t-0 xl:border-l xl:px-5">
								<p class="font-mono text-[11px] tracking-[.14em] text-sidebar-fg-dim uppercase">{t('portal.who_coming')}</p>
								<div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-x-8 md:grid-cols-2 xl:grid-cols-[minmax(0,1fr)]">
									{#each rows as row (row.id)}{@render rsvp(row, true, true)}{/each}
								</div>
								<a class="inline-flex min-h-11 items-center text-sm font-semibold text-sidebar-fg hover:underline" href={eventLink(event.event_id)} data-sveltekit-reset="false">{t('portal.event_details')} →</a>
							</div>
						</div>
					</article>
				{:else}
					<div class="card card-body flex-row items-center gap-3"><CircleCheck size={20} class="text-ok" aria-hidden="true" /><p class="text-sm text-muted">{t('portal.no_events')}</p></div>
				{/each}
			</section>
			<div class="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-1">
				{#if hasAttention}<div class="xl:hidden">{@render attention()}</div>{/if}
				{@render week()}
			</div>
			<section><News articles={data.home.news} home /></section>
			<div class="xl:hidden">{@render sponsors()}</div>
		</div>
		<aside class="hidden min-w-0 content-start gap-4 xl:grid">
			{#if hasAttention}{@render attention()}{/if}
			{@render family()}
			{@render sponsors()}
		</aside>
	</div>
	</div>
{/if}

<Sheet open={!!detail} title={detail?.event.title ?? calendarLabel} onclose={() => void goto(tab === 'calendar' ? calendarLink : '/member', { reset: false, replace: true })}>
	{#if detail}
		{@const event = detail.event}
		{@const audience = detail.attendance.length > 0 || detail.coaching.length > 0}
		<div class="grid gap-4 p-3 pt-0">
			<div class="overflow-hidden rounded-box"><EventHero {event} {background} {crest} /></div>
			<div class="card card-body">
				<h2 class="card-title"><CalendarDays size={16} aria-hidden="true" />{t('portal.when_where')}</h2>
				<p class="text-sm">{formatDateTime(event.start)}{event.end ? ' – ' + formatTime(event.end) : ''}</p>
				{#if event.gathering}<p class="text-sm text-muted">{t('portal.gathering', { when: formatDateTime(event.gathering) })}</p>{/if}
				{#if event.deadline}<p class="text-sm text-muted">{t('events.deadline')} · {formatDateTime(event.deadline)}</p>{/if}
				{#if event.location}
					<div class="mt-1 flex items-center gap-3">
						<MapPin size={18} class="shrink-0 text-muted" aria-hidden="true" />
						<span class="min-w-0 flex-1"><span class="block font-semibold text-ink">{event.location}</span>{#if addressLine(event.location_detail)}<span class="block text-sm text-muted">{addressLine(event.location_detail)}</span>{/if}</span>
						<a class="btn btn-outline btn-sm md:h-8" href={mapsHref(event.location_detail, event.location)} target="_blank" rel="noopener noreferrer">{t('portal.open_maps')}</a>
					</div>
				{/if}
				{#if event.notes}<p class="mt-1 border-t border-line pt-2 text-sm whitespace-pre-line text-slate">{event.notes}</p>{/if}
			</div>
			{#if audience && extras?.tasks.length && Date.parse(event.end ?? event.start) > Date.now()}
				<section class="card card-body">
					<h2 class="card-title"><ListChecks size={16} aria-hidden="true" />{t('portal.duties')}</h2>
					<div class="divide-y divide-rule">
						{#each extras.tasks as task (task.id)}
							<div class="grid gap-1 py-2">
								<div class="flex items-center gap-3">
									<span class="min-w-0 flex-1">
										<span class="block font-semibold text-ink">{task.title}</span>
										<span class="block text-xs text-muted">{task.open_slots ? t('portal.task_taken', { claimed: task.claimed, needed: task.needed }) : t('portal.task_covered')}{task.claimed_by.length ? ` · ${task.claimed_by.join(', ')}` : ''}</span>
									</span>
									{#if task.claimed_by_me}
										<button class="btn btn-outline btn-sm min-h-11 md:h-8 md:min-h-0" type="button" disabled={!!busy} onclick={() => claim(event.event_id, task.id, false)}>{t('portal.task_give_back')}</button>
									{:else if task.open_slots}
										<button class="btn btn-primary btn-sm min-h-11 md:h-8 md:min-h-0" type="button" disabled={!!busy} onclick={() => claim(event.event_id, task.id, true)}>{t('portal.duty_volunteer')}</button>
									{/if}
								</div>
								{#if task.description}<p class="text-xs text-slate">{task.description}</p>{/if}
								{#if errors[task.id]}<p class="text-sm text-error" role="alert">{errors[task.id]}</p>{/if}
							</div>
						{/each}
					</div>
				</section>
			{/if}
			{#if audience && (extras?.roster?.length || extras?.game)}
				<div class="card divide-y divide-rule overflow-hidden">
					{#if extras?.roster?.length}
						{@const counted = extras.roster}
						<a class="flex min-h-14 items-center gap-3 px-4 py-2" href="#who-going">
							<span class="grid size-10 shrink-0 place-items-center rounded-box bg-ok-bg text-ok-text"><Users size={18} aria-hidden="true" /></span>
							<span class="min-w-0 flex-1"><b class="block text-ink">{t('portal.who_going')}</b><span class="block truncate text-sm text-muted">{t('portal.going_summary', { going: counted.filter((p) => p.state === 'going').length, out: counted.filter((p) => p.state === 'out').length, waiting: counted.filter((p) => p.state === 'waiting' || p.state === 'maybe').length })}</span></span>
							<ChevronRight size={16} class="shrink-0 text-muted" aria-hidden="true" />
						</a>
					{/if}
					{#if extras?.game}
						<button type="button" class="flex min-h-14 w-full items-center gap-3 px-4 py-2 text-left" onclick={() => (timelineOpen = true)}>
							<span class="grid size-10 shrink-0 place-items-center rounded-box bg-subhead text-ink"><ListOrdered size={18} aria-hidden="true" /></span>
							<span class="min-w-0 flex-1"><b class="block text-ink">{t('portal.timeline_view')}</b>{#if extras.game.score}<span class="block truncate text-sm text-muted">{flipScore(extras.game.score, extras.game.is_home)}</span>{/if}</span>
							<ChevronRight size={16} class="shrink-0 text-muted" aria-hidden="true" />
						</button>
					{/if}
				</div>
			{/if}
			{#if event.kind === 'game' && extras?.follow}
				<div class="flex items-center gap-3 rounded-box border border-line px-4 py-2.5">
					<span class="min-w-0 flex-1 text-sm"><b class="text-ink">{extras.follow.directly ? t('portal.following_game') : extras.follow.via_team ? t('portal.following_team') : t('portal.follow_game')}</b><span class="block text-xs text-muted">{t('portal.follow_help')}</span></span>
					{#if !extras.follow.via_team || extras.follow.directly}
						<button type="button" class="btn btn-sm min-h-11 md:h-8 md:min-h-0 {extras.follow.directly ? 'btn-outline' : 'btn-primary'}" disabled={!!busy} onclick={() => toggleFollow(event.event_id, !extras?.follow?.directly)}>{extras.follow.directly ? t('portal.unfollow') : t('portal.follow_game')}</button>
					{/if}
				</div>
			{/if}
			{#if detail.coaching.length}
				<section class="card card-body py-2">
					<div class="divide-y divide-rule">{#each detail.coaching as duty (duty.member_id)}{@render staffLine(duty)}{/each}</div>
				</section>
			{/if}
			{#if detail.shared.length}
				<section class="card card-body py-2">
					<div class="divide-y divide-rule">{#each detail.shared as row (row.member_id)}{@render sharedLine(row)}{/each}</div>
				</section>
			{/if}
			{#if detail.attendance.length}
				<section class="card card-body">
					<h2 class="card-title"><UserRound size={16} aria-hidden="true" />{t('portal.reply')}</h2>
					<div class="divide-y divide-rule">{#each detail.attendance as row (row.id)}{@render rsvp(row, false, false, phone)}{/each}</div>
				</section>
			{/if}
			{#if detail.officiating.length}
				<section class="card card-body py-2">
					<div class="divide-y divide-rule">{#each detail.officiating as offer (offerKey(offer))}{@render officiating(offer)}{/each}</div>
				</section>
			{/if}
			<!-- A request to referee or officiate is only that: line-up, tasks and files are for the people invited to play and their staff. -->
			{#if audience && extras?.roster?.length}
				{@const roster = extras.roster}
				<section class="card card-body" id="who-going">
					<h2 class="card-title"><Users size={16} aria-hidden="true" />{t('portal.who_going')}</h2>
					<div class="grid gap-4">
						{#each rosterGroups as group (group.key)}
							<div>
								<h3 class="mb-1 flex items-baseline gap-2 font-mono text-[11px] tracking-[.14em] text-muted uppercase">{group.name}<span class="text-dim">{group.players.filter((p) => p.state === 'going').length}/{group.players.length}</span></h3>
								<ul class="grid gap-x-4 sm:grid-cols-2">
									{#each group.players as player (player.id)}
										{@const status = rosterStatus[player.state]}
										<li class="flex min-h-10 items-center gap-2 border-b border-rule py-1.5">
											<span class="w-7 shrink-0 text-right font-mono text-xs text-muted">{player.number !== null ? `#${player.number}` : ''}</span>
											<span class="min-w-0 flex-1 leading-tight {player.mine ? 'font-semibold text-club-dark' : 'text-ink'}">{player.name}{#if player.extra && player.position}<span class="block text-xs font-normal text-muted">{player.team ? t('portal.roster_extra_from', { team: player.team }) : t('portal.roster_extra')}</span>{/if}</span>
											{#if player.selected === true}<span class="badge badge-xs badge-success">{t('portal.picked')}</span>{:else if player.selected === false}<span class="badge badge-xs badge-ghost">{t('portal.not_picked')}</span>{/if}
											<span class="grid size-6 shrink-0 place-items-center rounded-full border {statusStyle(status.code)}" title={t(statusLabelKey(status.code))} role="img" aria-label={t(statusLabelKey(status.code))}><status.icon size={13} aria-hidden="true" /></span>
										</li>
									{/each}
								</ul>
							</div>
						{/each}
					</div>
					<p class="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs text-muted">
						{#each Object.values(rosterStatus) as status (status.code)}
							<span class="inline-flex items-center gap-1.5"><span class="grid size-5 place-items-center rounded-full border {statusStyle(status.code)}"><status.icon size={11} aria-hidden="true" /></span>{t(statusLabelKey(status.code))}</span>
						{/each}
					</p>
				</section>
			{/if}
			{#if audience && extras?.totals?.total}
				{@const totals = extras.totals}
				{@const parts = [
					{ key: 'going', code: 'present', bar: 'bg-ok', n: totals.going },
					{ key: 'maybe', code: 'maybe', bar: 'bg-warn', n: totals.maybe },
					{ key: 'waiting', code: 'no_response', bar: 'bg-dim', n: totals.waiting },
					{ key: 'out', code: 'absent', bar: 'bg-danger', n: totals.out }
				]}
				<section class="card card-body">
					<h2 class="card-title"><Users size={16} aria-hidden="true" />{t('portal.roster_title')}<span class="ml-auto font-mono text-xs font-normal text-muted">{totals.total}</span></h2>
					<div class="flex h-3 overflow-hidden rounded-full bg-subhead" role="img" aria-label={parts.map((part) => `${part.n} ${t(statusLabelKey(part.code))}`).join(', ')}>
						{#each parts as part (part.key)}{#if part.n}<span class="{part.bar} h-full" style="width: {(part.n / totals.total) * 100}%"></span>{/if}{/each}
					</div>
					<p class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
						{#each parts as part (part.key)}<span class="inline-flex items-center gap-1.5"><span class="size-2.5 rounded-full {part.bar}"></span><b class="text-ink">{part.n}</b>{t(statusLabelKey(part.code))}</span>{/each}
					</p>
				</section>
			{/if}
			{#if audience && extras?.game}
				{@const game = extras.game}
				{@const mine = new Set(people.map((person) => person.id))}
				<section class="card card-body">
					<h2 class="card-title"><Users size={16} aria-hidden="true" />{t('portal.lineup_dressed')}</h2>
					<p class="text-center font-display text-4xl leading-none font-extrabold tabular-nums text-ink">{flipScore(game.score, game.is_home)}</p>
					{#if game.lineup?.ours.length}
						<div class="flex flex-wrap gap-1.5">
							{#each game.lineup.ours as player (`${player.number}-${player.name}`)}
								<span class="badge gap-1.5 border {player.member_id && mine.has(player.member_id) ? 'border-club text-club-dark' : 'badge-outline'}">{player.number !== null ? `#${player.number} ` : ''}{player.name}{#if player.goals}<b class="text-ink">{player.goals} G</b>{/if}{#if player.assists}<b class="text-ink">{player.assists} A</b>{/if}</span>
							{/each}
						</div>
						<p class="text-xs text-muted">{t('portal.stat_legend')}</p>
					{/if}
				</section>
				<GameTimelineDialog {game} title={event.title} {crest} opponentCrest={event.opponent_logo} {background} bind:open={timelineOpen} />
			{:else if audience && extras?.lineup}
				<section class="card card-body">
					<h2 class="card-title"><Users size={16} aria-hidden="true" />{t('portal.lineup')}</h2>
					<div class="flex flex-wrap gap-1.5">
						{#each extras.lineup.players as player (player.id)}
							<span class="badge border {player.mine ? 'border-club text-club-dark' : 'badge-outline'}">{player.number !== null ? `#${player.number} ` : ''}{player.name}</span>
						{/each}
					</div>
					<p class="text-xs text-muted">{t('portal.lineup_counts', { going: extras.lineup.going, out: extras.lineup.out, waiting: extras.lineup.waiting })}</p>
				</section>
			{/if}
			{#if audience && extras?.attachments.length}
				<section class="card card-body">
					<h2 class="card-title"><FileText size={16} aria-hidden="true" />{t('portal.attachments')}</h2>
					{#each extras.attachments as file (file.id)}
						<a class="flex items-center gap-3 text-sm hover:text-brand" href={file.download_url} download><FileText size={16} class="shrink-0 text-muted" aria-hidden="true" /><span class="min-w-0 flex-1 truncate font-semibold text-ink">{file.name}</span><span class="text-xs text-muted">{sizeText(file.size)}</span></a>
					{/each}
				</section>
			{/if}
		</div>
	{/if}
</Sheet>

<style>
	.sponsor-carousel {
		scrollbar-width: none;
	}
	.sponsor-carousel::-webkit-scrollbar {
		display: none;
	}
	.sponsor-track {
		animation: sponsor-scroll var(--sponsor-duration, 30s) linear infinite;
	}
	.sponsor-carousel:hover .sponsor-track,
	.sponsor-carousel:active .sponsor-track,
	.sponsor-carousel:focus-within .sponsor-track {
		animation-play-state: paused;
	}
	/* The track holds two copies of the list: moving it half its width loops seamlessly. */
	@keyframes sponsor-scroll {
		to {
			transform: translateX(calc(-50% - 0.25rem));
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.sponsor-track {
			animation: none;
		}
		.sponsor-dup {
			display: none;
		}
	}
</style>
