<script lang="ts">
	import { onMount } from 'svelte';
	import { Maximize, Timer } from '@lucide/svelte';
	import QRCode from 'qrcode';
	import { page } from '$app/state';
	import ClubCrest from '#lib/components/ClubCrest.svelte';
	import ScreenGames from '#lib/components/tournaments/public/ScreenGames.svelte';
	import ScreenTable from '#lib/components/tournaments/public/ScreenTable.svelte';
	import { api } from '#lib/management-api.ts';
	import { getLang, t } from '#lib/i18n.svelte.ts';
	import { pageTitle } from '#lib/title.svelte.ts';
	import { screenSlides } from '#lib/tournaments-screen.ts';
	import type { PublicSchedule, PublicSponsor, TournamentDetail } from '#lib/tournaments-public.ts';

	/** The frame of a venue screen: no scrolling, everything sized to the screen, pages that change by themselves and fresh data. */
	const REFRESH = 20_000;
	let { data } = $props();

	// the server's data first, then what the screen fetched itself: a failed refresh keeps the last known state on the wall
	let fresh = $state<{ detail: TournamentDetail; schedule: PublicSchedule } | null>(null);
	let offline = $state(false);
	const detail = $derived(fresh?.detail ?? data.detail);
	const schedule = $derived(fresh?.schedule ?? data.schedule);
	const club = $derived(data.mode === 'club' ? data.branding : null);

	const slides = $derived(screenSlides(detail, schedule, data.view));
	let tick = $state(0);
	const index = $derived(slides.length ? tick % slides.length : 0);
	const slide = $derived(slides[index]);
	let now = $state(new Date());

	async function refresh() {
		const slug = encodeURIComponent(detail.slug);
		const [d, s] = await Promise.all([api<TournamentDetail>('GET', `/public/tournaments/${slug}`), api<PublicSchedule>('GET', `/public/tournaments/${slug}/schedule`)]);
		offline = !(d.ok && d.data && s.ok && s.data);
		if (d.ok && d.data && s.ok && s.data) fresh = { detail: d.data, schedule: s.data };
	}

	onMount(() => {
		const clock = setInterval(() => (now = new Date()), 1000);
		const poll = setInterval(refresh, REFRESH);
		// keep the screen on where the browser can
		let lock: { release(): Promise<void> } | null = null;
		const wake = async () => {
			try {
				if (document.visibilityState === 'visible') lock = await (navigator as any).wakeLock?.request('screen');
			} catch {
				// refused (power saving): the screen settings decide
			}
		};
		void wake();
		document.addEventListener('visibilitychange', wake);
		return () => {
			clearInterval(clock);
			clearInterval(poll);
			document.removeEventListener('visibilitychange', wake);
			void lock?.release();
		};
	});
	// seconds until the next page, counted down one by one so the number shown is the one that switches
	let left = $state(0);
	const countdown = $derived(left || data.seconds); // before the timer runs (server render)
	$effect(() => {
		const seconds = data.seconds;
		left = seconds;
		const timer = setInterval(() => {
			if (left > 1) left -= 1;
			else {
				tick += 1;
				left = seconds;
			}
		}, 1000);
		return () => clearInterval(timer);
	});

	// where the audience follows along, as text to type and as a code to scan
	const followPath = $derived(detail.path ? `/tournaments/${detail.path}` : '');
	const followUrl = $derived(`${page.url.origin}${followPath}`);
	let qr = $state('');
	$effect(() => {
		const url = followUrl;
		QRCode.toString(url, { type: 'svg', margin: 2, errorCorrectionLevel: 'M' })
			.then((svg) => (qr = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`))
			.catch(() => (qr = '')); // the address next to it still works
	});

	const SPONSOR_SPEED = 60; // pixels a second, however many there are
	const sponsors = $derived(detail.sponsors.filter((sp) => sp.logo_url));
	let sponsorRoom = $state(0);
	let sponsorWidth = $state(0);
	const rolling = $derived(sponsorWidth > sponsorRoom && sponsorRoom > 0);

	const clockLabel = $derived(new Intl.DateTimeFormat(getLang(), { hour: '2-digit', minute: '2-digit' }).format(now));
	const fullscreen = () => void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());
</script>

<svelte:head>
	<title>{pageTitle(`${detail.name} · ${slide ? t(`ts.screen.${slide.view}`) : ''}`)}</title>
	<meta name="robots" content="noindex, nofollow" />
</svelte:head>

{#snippet sponsor(sp: PublicSponsor)}
	<li class="flex h-[6vh] shrink-0 items-center rounded-md bg-white px-[0.6vw]"><img src={sp.logo_url} alt={sp.name} class="h-[4.6vh] w-auto max-w-[10vw] object-contain" /></li>
{/snippet}

<div class="group flex h-dvh flex-col gap-[1.4vh] overflow-hidden bg-primary px-[2vw] py-[1.8vh] font-sans text-primary-content" style="font-size:min(2.2vh, 1.4vw)">
	<header class="flex shrink-0 items-center gap-[1.5vw]">
		{#if club}<ClubCrest name={club.name} logoUrl={club.logo_url} size={64} />{/if}
		<div class="min-w-0 flex-1">
			<h1 class="truncate font-display text-[2.2em] leading-none font-extrabold tracking-[.02em] uppercase">{detail.name}</h1>
			<p class="mt-[0.3em] truncate font-display text-[1.3em] font-bold tracking-[.14em] uppercase opacity-75">{slide ? t(`ts.screen.${slide.view}`) : ''}{slide?.title ? ` · ${slide.title}` : ''}</p>
		</div>
		<button type="button" class="cursor-pointer rounded-lg p-2 opacity-0 group-hover:opacity-80 focus-visible:opacity-100" aria-label={t('ts.screen.fullscreen')} title={t('ts.screen.fullscreen')} onclick={fullscreen}><Maximize size={26} aria-hidden="true" /></button>
		<time class="font-display text-[3em] leading-none font-extrabold tabular-nums">{clockLabel}</time>
	</header>

	<main class="min-h-0 flex-1">
		{#if !slide}
			<p class="flex h-full items-center justify-center text-[2em] opacity-75">{t(`ts.screen.no_${data.view || 'upcoming'}`)}</p>
		{:else if slide.kind === 'games'}
			<ScreenGames games={slide.games} rows={slide.rows} />
		{:else}
			<div class="grid h-full gap-[1.5vw] {slide.tables.length > 1 ? 'grid-cols-2' : 'grid-cols-1'}">
				{#each slide.tables as table (table.key)}<ScreenTable {table} big={slide.tables.length === 1} />{/each}
			</div>
		{/if}
	</main>

	<footer class="flex h-[14vh] shrink-0 items-center gap-[1.5vw]">
		<div class="flex shrink-0 items-center gap-[1vw]">
			{#if qr}<img src={qr} alt={t('ts.screen.qr_alt')} class="size-[14vh] rounded-lg bg-white" />{/if}
			<p class="leading-snug">
				{#if offline}
					<span class="block text-[0.95em] opacity-75" role="status">{t('ts.screen.offline')}</span>
				{:else}
					<span class="block font-display text-[1.5em] font-extrabold tracking-[.06em] uppercase">{t('ts.screen.scan')}</span>
				{/if}
				<span class="block text-[0.95em] opacity-75">{t('ts.screen.follow')} <strong class="font-mono">{page.url.host}{followPath}</strong></span>
			</p>
		</div>
		<!-- sponsors stand still while they all fit; otherwise they roll past, followed by a copy so there is never a gap -->
		<div class="min-w-0 flex-1 overflow-hidden {rolling ? 'fade' : ''}" bind:clientWidth={sponsorRoom}>
			<div class="flex w-max {rolling ? 'roll' : 'mx-auto'}" style={rolling ? `animation-duration:${sponsorWidth / SPONSOR_SPEED}s` : ''}>
				<ul class="flex shrink-0 items-center gap-[1.5vw] px-[0.75vw]" bind:offsetWidth={sponsorWidth}>
					{#each sponsors as sp (sp.name)}{@render sponsor(sp)}{/each}
				</ul>
				{#if rolling}
					<ul class="flex shrink-0 items-center gap-[1.5vw] px-[0.75vw]" aria-hidden="true">
						{#each sponsors as sp (sp.name)}{@render sponsor(sp)}{/each}
					</ul>
				{/if}
			</div>
		</div>
		{#if slides.length > 1}
			<p class="flex shrink-0 items-center gap-[0.9em] font-mono text-[0.9em]">
				<span class="opacity-75">{index + 1} / {slides.length}</span>
				<span class="flex items-center gap-[0.5em]" title={t('ts.screen.next_in', { n: countdown })}><Timer class="size-[1.1em] opacity-75" aria-hidden="true" />
					<span class="block h-[1.1vh] w-[12vw] overflow-hidden rounded-full bg-primary-content/20" aria-hidden="true">
						<!-- a new bar per page, so it starts full again; only once the timer runs, so both start together -->
						{#if left}{#key `${tick}-${data.seconds}`}<span class="drain block h-full w-full rounded-full bg-primary-content" style="animation-duration:{data.seconds}s"></span>{/key}{/if}
					</span><span class="inline-block min-w-[3.5ch] text-right tabular-nums" aria-hidden="true">{countdown}s</span><span class="sr-only">{t('ts.screen.next_in', { n: countdown })}</span></span>
			</p>
		{/if}
	</footer>
</div>

<style>
	.roll {
		animation: roll linear infinite;
	}
	@keyframes roll {
		to {
			transform: translateX(-50%);
		}
	}
	.fade {
		mask-image: linear-gradient(to right, transparent, black 3vw, black calc(100% - 3vw), transparent);
	}
	.drain {
		transform-origin: left;
		animation: drain linear forwards;
	}
	@keyframes drain {
		from {
			transform: scaleX(1);
		}
		to {
			transform: scaleX(0);
		}
	}
</style>
