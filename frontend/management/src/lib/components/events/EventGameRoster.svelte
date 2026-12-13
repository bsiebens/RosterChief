<script lang="ts">
	import { invalidateAll } from '$app/navigation';
	import { Link2, Unlink, Users, Wand2 } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import EntityPicker from '#lib/components/EntityPicker.svelte';
	import PlayerFace from '#lib/components/analytics/PlayerFace.svelte';
	import { t } from '#lib/i18n.svelte.ts';
	import { memberHref } from '#lib/attendance.ts';
	import { api } from '#lib/management-api.ts';
	import type { AutoMatch, GameLineup, LineupPlayer } from '#lib/events/types.ts';

	/** Who dressed, from the competition's game page: one team at a time (switch on top), goalies first, then defence, then forwards. */
	let { lineup, eventId, canMatch = false }: { lineup: GameLineup; eventId: string; canMatch?: boolean } = $props();
	const ORDER: Record<string, number> = { GO: 0, DF: 1, FW: 2 };
	const sorted = (list: LineupPlayer[]) => [...list].sort((a, b) => (ORDER[a.pos] ?? 9) - (ORDER[b.pos] ?? 9) || (a.number ?? 999) - (b.number ?? 999));
	let side = $state<'ours' | 'theirs'>('ours');
	const ours = $derived(side === 'ours');
	const list = $derived(sorted(ours ? lineup.ours : lineup.theirs));
	const posLabel = (pos: string) => (pos ? t(`events.roster.pos.${pos}`) : '');

	// -- linking players to members: a guest from another team, or a name the roster did not match --
	let busy = $state(false);
	let linking = $state<string | null>(null); // the player key whose picker is open
	let picked = $state('');
	let note = $state<{ kind: 'success' | 'error' | 'info'; text: string } | null>(null);
	// A result notice goes away by itself; an error stays until the next action.
	$effect(() => {
		if (!note || note.kind === 'error') return;
		const current = note;
		const timer = setTimeout(() => {
			if (note === current) note = null;
		}, 6000);
		return () => clearTimeout(timer);
	});
	const unlinked = $derived(lineup.ours.filter((p) => !p.member_id).length);

	async function run(call: () => Promise<{ ok: boolean; message?: string }>) {
		busy = true;
		note = null;
		const res = await call();
		if (res.ok) await invalidateAll();
		else note = { kind: 'error', text: res.message || t('common.error.generic') };
		busy = false;
		return res.ok;
	}
	$effect(() => {
		const key = linking;
		const member = picked;
		if (!key || !member) return;
		void run(() => api('PUT', `/events/${eventId}/game-sheet/matches`, { body: { key, member_id: member } })).then((ok) => {
			if (ok) linking = null;
			picked = '';
		});
	});
	const unlink = (p: LineupPlayer) => run(() => api('DELETE', `/events/${eventId}/game-sheet/matches`, { query: { key: p.key ?? '' } }));
	async function autoMatch() {
		busy = true;
		note = null;
		const res = await api<AutoMatch>('POST', `/events/${eventId}/game-sheet/auto-match`);
		if (res.ok && res.data) {
			const found = res.data.matched.length;
			const missing = res.data.unmatched.length;
			note = { kind: found ? 'success' : 'info', text: t(found ? 'events.roster.auto_done' : 'events.roster.auto_none', { found, missing }) };
			await invalidateAll();
		} else note = { kind: 'error', text: res.message || t('common.error.generic') };
		busy = false;
	}
</script>

<section class="card overflow-hidden">
	<header class="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-subhead px-4 py-2.5">
		<h3 class="flex items-center gap-2 font-display text-base font-extrabold tracking-[.04em] text-ink uppercase"><Users size={16} aria-hidden="true" /> {t('events.tab.roster')}</h3>
		<div class="flex items-center gap-1 " role="group" aria-label={t('events.tab.roster')}>
			{#each [{ key: 'ours', label: lineup.ours_label }, { key: 'theirs', label: lineup.theirs_label }] as s (s.key)}
				<button type="button" class="max-w-36 truncate rounded-md px-3 py-1 font-display text-xs font-bold tracking-[.06em] uppercase {side === s.key ? 'border border-ink bg-ink text-white' : 'border border-line text-muted hover:text-ink'}" aria-pressed={side === s.key} onclick={() => (side = s.key as 'ours' | 'theirs')}>{s.label}</button>
			{/each}
		</div>
	</header>
	{#if canMatch && ours && unlinked}
		<div class="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-xs text-muted">
			<span>{t(unlinked === 1 ? 'events.roster.unlinked_one' : 'events.roster.unlinked', { n: unlinked })}</span>
			<button class="btn btn-outline btn-sm gap-1" type="button" onclick={autoMatch} disabled={busy}><Wand2 size={14} aria-hidden="true" /> {t('events.roster.auto')}</button>
		</div>
	{/if}
	{#if note}<div class="px-4 pt-1 pb-3"><Alert kind={note.kind}>{note.text}</Alert></div>{/if}
	{#if list.length}
		<table class="table table-fixed border-t border-line">
			<thead>
				<tr>
					<th class="w-12">{t('events.roster.pos')}</th>
					<th class="w-10 text-right">{t('events.roster.nr')}</th>
					<th>{t('events.roster.name')}</th>
					{#if ours}<th class="w-8 text-right" title={t('gamestats.goals')}>{t('gamestats.abbr.g')}</th><th class="w-8 text-right" title={t('gamestats.assists')}>{t('gamestats.abbr.a')}</th><th class="w-10 text-right" title={t('gamestats.pim')}>{t('gamestats.abbr.pim')}</th>{/if}
				</tr>
			</thead>
			<tbody>
				{#each list as p, i (`${p.number}-${p.name}-${i}`)}
					<tr>
						<td><span class="badge badge-sm border {p.pos === 'GO' ? 'border-club bg-club/10 text-club-dark' : 'border-line bg-subhead text-muted'}" title={posLabel(p.pos)}>{p.pos || '–'}</span></td>
						<td class="text-right font-mono text-sm">{p.number ?? '–'}</td>
						<td>
							<span class="flex items-center gap-2">
								<PlayerFace photoUrl={ours ? (p.photo_url ?? null) : null} initials={p.initials} size="size-7" />
								{#if ours && p.member_id}<a class="link min-w-0 truncate font-semibold" href={memberHref(p.member_id)}>{p.name}</a>{:else}<span class="min-w-0 truncate font-semibold text-ink">{p.name}</span>{/if}
								{#if ours && canMatch && p.key}
									{#if p.manual}
										<button class="btn btn-ghost btn-xs shrink-0 gap-1" type="button" title={t('events.roster.unlink')} aria-label={t('events.roster.unlink')} onclick={() => unlink(p)} disabled={busy}><Unlink size={12} aria-hidden="true" /></button>
									{:else if !p.member_id}
										<button class="btn btn-ghost btn-xs shrink-0 gap-1" type="button" title={t('events.roster.link')} aria-label={t('events.roster.link')} onclick={() => (linking = linking === p.key ? null : (p.key ?? null))} disabled={busy}><Link2 size={12} aria-hidden="true" /></button>
									{/if}
								{/if}
							</span>
							{#if ours && canMatch && linking && linking === p.key}
								<div class="mt-2"><EntityPicker kind="member" name="player_match" label={t('events.roster.link_to', { name: p.name })} bind:value={picked} compact /></div>
							{/if}
						</td>
						{#if ours}
							<td class="text-right font-mono text-sm">{p.goals || ''}</td>
							<td class="text-right font-mono text-sm">{p.assists || ''}</td>
							<td class="text-right font-mono text-sm">{p.penalty_minutes || ''}</td>
						{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="px-4 py-3 text-sm text-muted">{t('events.roster.none')}</p>
	{/if}
</section>
