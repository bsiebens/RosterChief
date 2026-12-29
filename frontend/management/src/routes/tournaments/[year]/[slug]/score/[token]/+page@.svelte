<script lang="ts">
	import { onMount } from 'svelte';
	import { ChevronRight, LogOut } from '@lucide/svelte';
	import { page } from '$app/state';
	import Alert from '#lib/components/Alert.svelte';
	import Field from '#lib/components/Field.svelte';
	import GameScreen from '#lib/components/tournaments/GameScreen.svelte';
	import LiveBadge from '#lib/components/tournaments/LiveBadge.svelte';
	import { api } from '#lib/management-api.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import { pageTitle } from '#lib/title.svelte.ts';
	import { fmtDateTime, type GameTimeline, type MatchDoc } from '#lib/tournaments.svelte.ts';

	/** Keeping score on one field without an account: PIN and name once, then the games of that field. The open game is `?game=`. */
	const REFRESH = 30_000;
	const slug = $derived(page.params.slug ?? '');
	const token = $derived(page.params.token ?? '');
	const prefix = $derived(`/public/tournaments/${encodeURIComponent(slug)}/score/${encodeURIComponent(token)}`);
	const gameId = $derived(page.url.searchParams.get('game'));

	type Info = { tournament: { name: string; clock_direction: string; start_date: string; end_date: string }; field: { name: string }; open: boolean };
	let info = $state<Info | null>(null);
	let gone = $state(false);
	let access = $state('');
	let matches = $state<MatchDoc[]>([]);
	let game = $state<GameTimeline | null>(null);
	let failed = $state(false);
	const headers = $derived({ 'x-scorekeeper-access': access });

	// sessionStorage: closing the tab on a shared computer ends the session
	const key = () => `sk_${token.slice(0, 16)}`;
	function signOut() {
		access = '';
		sessionStorage.removeItem(key());
	}

	async function load(id = gameId) {
		if (!access) return;
		const res = await api<any>('GET', id ? `${prefix}/matches/${id}/events` : `${prefix}/matches`, { headers });
		if (res.status === 401) return signOut();
		if (res.status === 403 && info) info = { ...info, open: false };
		failed = !res.ok;
		if (!res.ok) return;
		if (id) game = res.data;
		else matches = res.data.results;
	}

	$effect(() => {
		const id = gameId;
		if (!access) return;
		game = null;
		void load(id);
	});

	onMount(() => {
		void (async () => {
			const res = await api<Info>('GET', prefix);
			if (res.ok && res.data) info = res.data;
			else gone = true;
			access = sessionStorage.getItem(key()) ?? '';
		})();
		const poll = setInterval(() => load(), REFRESH);
		return () => clearInterval(poll);
	});

	let pin = $state('');
	let name = $state('');
	let problem = $state('');
	let busy = $state(false);
	async function signIn(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		problem = '';
		const res = await api<{ access: string }>('POST', `${prefix}/access`, { body: { pin: pin.trim(), name: name.trim() } });
		busy = false;
		if (!res.ok || !res.data) {
			problem = t(res.status === 401 ? 'sk.wrong_pin' : res.status === 429 ? 'sk.too_many' : 'common.error.generic');
			return;
		}
		pin = '';
		access = res.data.access;
		sessionStorage.setItem(key(), access);
	}

	const href = (id: string) => `${page.url.pathname}?game=${id}`;
	const score = (m: MatchDoc) => (m.score_home === null ? '–' : `${m.score_home} : ${m.score_away}`);
</script>

<svelte:head><title>{pageTitle(t('sk.title'))}</title><meta name="robots" content="noindex" /></svelte:head>

<div class="min-h-screen bg-paper font-sans text-slate">
	<header class="flex flex-wrap items-center justify-between gap-3 bg-primary px-4 py-3 text-primary-content">
		<div class="min-w-0">
			<p class="font-mono text-[11px] tracking-[.12em] uppercase opacity-80">{t('sk.title')}</p>
			<h1 class="truncate font-display text-lg font-extrabold uppercase">{info ? `${info.tournament.name} · ${info.field.name}` : ''}</h1>
		</div>
		{#if access}<button class="btn btn-sm gap-1.5 bg-white text-ink" type="button" onclick={signOut}><LogOut size={14} aria-hidden="true" /> {t('sk.sign_out')}</button>{/if}
	</header>

	<main class="mx-auto grid max-w-5xl gap-4 px-4 py-5">
		{#if gone}
			<Alert kind="error">{t('sk.gone')}</Alert>
		{:else if info && !info.open}
			<Alert kind="error">{t('sk.closed')}</Alert>
		{:else if info && !access}
			<form class="card card-body mx-auto w-full max-w-sm gap-3" onsubmit={signIn}>
				<p class="text-sm text-muted">{t('sk.intro')}</p>
				{#if problem}<Alert kind="error">{problem}</Alert>{/if}
				<Field label={t('sk.name')} maxlength={80} required bind:value={name} />
				<Field label={t('sk.pin')} inputmode="numeric" autocomplete="off" maxlength={6} required bind:value={pin} />
				<button class="btn btn-primary" type="submit" disabled={busy}>{t('sk.start')}</button>
			</form>
		{:else if info && gameId}
			{#if failed}<Alert kind="error">{t('common.error.generic')}</Alert>{/if}
			{#if game && game.match.id === gameId}
				{#key gameId}
					<GameScreen {game} matchId={gameId} clockDirection={info.tournament.clock_direction} canOperate {prefix} {headers} refresh={() => load()} backHref={page.url.pathname} gameHref={href} />
				{/key}
			{/if}
		{:else if info}
			{#if failed}<Alert kind="error">{t('common.error.generic')}</Alert>{/if}
			<ul class="grid gap-2">
				{#each matches as m (m.id)}
					<li>
						<a class="card card-body flex-row items-center gap-3 hover:border-club" href={href(m.id)}>
							<div class="min-w-0 flex-1">
								<p class="text-xs text-muted">{[m.scheduled_start ? fmtDateTime(m.scheduled_start) : '', m.round_label, m.leg ? t('tn.leg', { n: m.leg }) : ''].filter(Boolean).join(' · ')}</p>
								<strong class="font-display text-ink">{m.home_display} – {m.away_display}</strong>
							</div>
							{#if m.status === 'in_progress'}<LiveBadge />{/if}
							<span class="font-mono font-bold text-ink">{score(m)}</span>
							<ChevronRight size={16} aria-hidden="true" />
						</a>
					</li>
				{:else}
					<li class="text-sm text-muted">{t('sk.no_games')}</li>
				{/each}
			</ul>
		{/if}
	</main>
</div>
