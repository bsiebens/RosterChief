<script lang="ts">
	import { Copyright, Store } from '@lucide/svelte';
	import ClubCrest from '#lib/components/ClubCrest.svelte';
	import LangSwitcher from '#lib/components/LangSwitcher.svelte';
	import { t } from '#lib/i18n.svelte.ts';

	/** The frame of the public store pages: a club-branded hero, a wide content area and the language switch. */
	let { data, children } = $props();
	const club = $derived(data.mode === 'club' ? data.branding : null);
</script>

<div class="min-h-screen bg-paper font-sans text-slate">
	<header class="relative overflow-hidden bg-primary text-primary-content" style="background-image: radial-gradient(60rem 28rem at 85% -20%, color-mix(in srgb, var(--color-club) 70%, transparent), transparent), linear-gradient(120deg, color-mix(in srgb, var(--color-club) 40%, var(--color-primary)), var(--color-primary) 70%);">
		<div class="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 pt-4 sm:px-6">
			<a href="/store" class="flex items-center gap-2.5 opacity-90 hover:opacity-100">
				{#if club}<ClubCrest name={club.name} logoUrl={club.logo_url} size={32} />{/if}
				<span class="font-display text-sm font-extrabold tracking-[.1em] uppercase">{club?.name ?? t('store.kicker')}</span>
			</a>
			<LangSwitcher />
		</div>
		<div class="mx-auto max-w-6xl px-4 py-7 sm:px-6 sm:py-10">
			<p class="flex items-center gap-2 font-mono text-xs tracking-[.12em] uppercase opacity-80"><Store size={14} aria-hidden="true" />{t('store.kicker')}</p>
			<h1 class="mt-2 font-display text-4xl leading-[1.05] font-extrabold tracking-[.01em] uppercase break-words sm:text-5xl">{t('store.title')}</h1>
		</div>
	</header>

	<main class="mx-auto grid max-w-6xl gap-5 px-4 py-6 sm:px-6 sm:py-8">{@render children()}</main>

	<footer class="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 pb-8 sm:px-6">
		<p class="flex items-center gap-1 font-mono text-[11px] text-muted"><Copyright size={12} aria-hidden="true" /> RosterChief {new Date().getFullYear()}</p>
	</footer>
</div>
