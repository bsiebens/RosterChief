<script lang="ts">
	import { Check, Copy, ExternalLink, Printer } from '@lucide/svelte';
	import Field from '#lib/components/Field.svelte';
	import ScorekeeperLinks from '#lib/components/tournaments/ScorekeeperLinks.svelte';
	import { statusPill } from '#lib/components/tournaments/headerBadge.svelte';
	import { usePageHeader } from '#lib/header.svelte.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import { pageTitle } from '#lib/title.svelte.ts';

	let { data } = $props();
	const tn = $derived(data.tournament);
	const api = $derived(`/api/v1/tournaments/${tn.id}`);

	const prints = $derived([
		{ title: t('tn.disp.referees'), help: t('tn.disp.referees_help'), links: [{ href: `${api}/referees/pdf`, label: t('tn.ref.print_planning') }, { href: `${api}/referees/pdf/personal`, label: t('tn.ref.print_sheets') }] },
		{
			title: t('tn.disp.bench'),
			help: t('tn.disp.bench_help'),
			links: [{ href: `${api}/schedule/pdf/bench`, label: t('tn.disp.all_fields') }, ...(data.fields.length > 1 ? data.fields.map((f) => ({ href: `${api}/schedule/pdf/bench?field_id=${f.id}`, label: f.name })) : [])]
		},
		{ title: t('tn.disp.poster'), help: t('tn.disp.poster_help'), links: [{ href: `${api}/schedule/pdf/poster`, label: 'A4' }, { href: `${api}/schedule/pdf/poster?size=a3`, label: 'A3' }] }
	]);

	let seconds = $state('15');
	const query = $derived(Number(seconds) >= 5 && Number(seconds) !== 15 ? `?seconds=${Math.round(Number(seconds))}` : '');
	const screens = $derived(
		(['', 'upcoming', 'results', 'standings'] as const).map((view) => ({ label: t(`tn.disp.${view || 'all'}`), path: `${tn.public_path}/screen${view ? `/${view}` : ''}${query}` }))
	);
	let copied = $state('');
	async function copy(path: string) {
		try {
			await navigator.clipboard.writeText(`${location.origin}${path}`);
			copied = path;
		} catch {
			// no clipboard (an insecure origin): the link itself can still be selected
		}
	}

	usePageHeader(() => ({ badge: statusPill, title: tn.name, context: t('tn.tab.displays') }));
</script>

<svelte:head><title>{pageTitle(t('tn.tab.displays'))}</title></svelte:head>

<div class="grid items-start gap-5 xl:grid-cols-2">
	<section class="grid gap-3">
		<h2 class="font-display text-sm font-extrabold tracking-[.1em] text-ink uppercase">{t('tn.disp.prints')}</h2>
		{#each prints as p (p.title)}
			<div class="card card-body gap-2">
				<strong class="font-display text-ink">{p.title}</strong>
				<p class="text-sm text-muted">{p.help}</p>
				<div class="flex flex-wrap gap-2">
					{#each p.links as l (l.href)}<a class="btn btn-outline btn-sm gap-1.5" href={l.href} target="_blank" rel="noopener"><Printer size={14} aria-hidden="true" /> {l.label}</a>{/each}
				</div>
			</div>
		{/each}
	</section>

	<section class="grid gap-3">
		<h2 class="font-display text-sm font-extrabold tracking-[.1em] text-ink uppercase">{t('tn.disp.screens')}</h2>
		<div class="card card-body gap-3">
			<p class="text-sm text-muted">{t('tn.disp.screens_help')}</p>
			<div class="max-w-48"><Field label={t('tn.disp.seconds')} type="number" min="5" max="600" bind:value={seconds} /></div>
			<ul class="grid gap-2">
				{#each screens as sc (sc.label)}
					<li class="flex flex-wrap items-center gap-3 rounded-lg border border-line p-3">
						<div class="min-w-0 flex-1">
							<strong class="font-display text-ink">{sc.label}</strong>
							<p class="truncate font-mono text-xs text-muted">{sc.path}</p>
						</div>
						<button class="btn btn-outline btn-sm gap-1.5" type="button" onclick={() => copy(sc.path)}>{#if copied === sc.path}<Check size={14} aria-hidden="true" /> {t('tn.disp.copied')}{:else}<Copy size={14} aria-hidden="true" /> {t('tn.disp.copy')}{/if}</button>
						<a class="btn btn-primary btn-sm gap-1.5" href={sc.path} target="_blank" rel="noopener"><ExternalLink size={14} aria-hidden="true" /> {t('tn.disp.open')}</a>
					</li>
				{/each}
			</ul>
		</div>
	</section>

	<ScorekeeperLinks tournamentId={tn.id} publicPath={tn.public_path} rows={data.scorekeepers} />
</div>
