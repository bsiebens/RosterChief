<script lang="ts">
	import { ExternalLink, KeyRound, Trash2 } from '@lucide/svelte';
	import QRCode from 'qrcode';
	import Alert from '#lib/components/Alert.svelte';
	import { t } from '#lib/i18n.svelte.ts';
	import { Runner } from '#lib/tournaments.svelte.ts';

	type Row = { field: { id: string; name: string }; link: { token: string; pin: string } | null };
	let { tournamentId, publicPath, rows }: { tournamentId: string; publicPath: string; rows: Row[] } = $props();
	const run = new Runner();
	const base = $derived(`/tournaments/${tournamentId}/scorekeepers`);
	const path = (token: string) => `${publicPath}/score/${token}`;

	/** The QR code of a link, drawn once the page is in the browser (it needs the address the club is reached on). */
	const qr = (token: string) => (node: HTMLCanvasElement) => void QRCode.toCanvas(node, `${location.origin}${path(token)}`, { width: 120, margin: 1 });
</script>

<section class="grid gap-3">
	<h2 class="font-display text-sm font-extrabold tracking-[.1em] text-ink uppercase">{t('sk.links')}</h2>
	<div class="card card-body gap-3">
		<p class="text-sm text-muted">{t('sk.links_help')}</p>
		{#if run.error}<Alert kind="error">{run.error}</Alert>{/if}
		<ul class="grid gap-2">
			{#each rows as r (r.field.id)}
				<li class="flex flex-wrap items-center gap-3 rounded-lg border border-line p-3">
					{#if r.link}{#key r.link.token}<canvas {@attach qr(r.link.token)} aria-hidden="true"></canvas>{/key}{/if}
					<div class="min-w-0 flex-1">
						<strong class="font-display text-ink">{r.field.name}</strong>
						{#if r.link}<p class="text-sm">{t('sk.pin')}: <span class="font-mono text-lg font-bold text-ink">{r.link.pin}</span></p>{/if}
					</div>
					<button class="btn btn-outline btn-sm gap-1.5" type="button" disabled={run.busy} onclick={() => run.post(`${base}/${r.field.id}`)}><KeyRound size={14} aria-hidden="true" /> {r.link ? t('sk.renew') : t('sk.make')}</button>
					{#if r.link}
						<button class="btn btn-outline btn-error btn-sm gap-1.5" type="button" disabled={run.busy} onclick={() => run.del(`${base}/${r.field.id}`)}><Trash2 size={14} aria-hidden="true" /> {t('sk.revoke')}</button>
						<a class="btn btn-primary btn-sm gap-1.5" href={path(r.link.token)} target="_blank" rel="noopener"><ExternalLink size={14} aria-hidden="true" /> {t('tn.disp.open')}</a>
					{/if}
				</li>
			{:else}
				<li class="text-sm text-muted">{t('sk.no_fields')}</li>
			{/each}
		</ul>
	</div>
</section>
