<script lang="ts">
	import ClubCrest from '#lib/components/ClubCrest.svelte';
	import LiveBadge from '#lib/components/tournaments/LiveBadge.svelte';
	import { t } from '#lib/i18n.svelte.ts';
	import { timeLabel, tieWinner, type TeamRef, type Tie } from '#lib/tournaments-public.ts';
	import { otherDay } from '#lib/tournaments-screen.ts';

	/** One page of games on a venue screen: `rows` equal lines, so the page always fits. */
	let { games, rows }: { games: Tie[]; rows: number } = $props();
</script>

{#snippet side(team: TeamRef | null, display: string, win: boolean, end: boolean)}
	<div class="flex min-w-0 items-center gap-[0.7em] {end ? 'flex-row-reverse text-right' : ''}">
		{#if team}<ClubCrest name={team.name} logoUrl={team.logo_url} size={44} bg={team.primary_color || undefined} />{/if}
		<span class="min-w-0 truncate font-display text-[1.65em] leading-tight {team ? '' : 'px-[0.15em] italic opacity-60'} {win ? 'font-extrabold' : 'font-semibold'}">{team?.name ?? display}</span>
	</div>
{/snippet}

<ul class="grid h-full grid-cols-1 gap-[0.8vh]" style="grid-template-rows:repeat({rows}, minmax(0, 1fr))">
	{#each games as x (x.id)}
		{@const winner = tieWinner(x)}
		{@const shown = x.done || x.live}
		<li class="grid grid-cols-[8.5em_minmax(0,1fr)_7em_minmax(0,1fr)_11em] items-center gap-[1vw] overflow-hidden rounded-xl bg-white px-[1.2vw] text-ink {x.live ? 'ring-4 ring-danger' : ''}">
			<div class="min-w-0 leading-tight">
				<p class="font-display text-[1.7em] font-extrabold tabular-nums">{x.start ? timeLabel(x.start) : t('tp.tbd')}</p>
				{#if x.start && otherDay(x.start)}<p class="truncate text-[0.85em] text-muted">{otherDay(x.start)}</p>{/if}
			</div>
			{@render side(x.m.home_team, x.m.home_display, winner === 'home', true)}
			<div class="text-center leading-tight">
				<p class="font-display text-[2.2em] font-extrabold tabular-nums">{shown ? `${x.home ?? 0} – ${x.away ?? 0}` : '–'}</p>
				{#if x.done && x.m.penalty_home !== null && x.m.penalty_away !== null}<p class="font-mono text-[0.75em] text-muted">({x.m.penalty_home} – {x.m.penalty_away})</p>{/if}
			</div>
			{@render side(x.m.away_team, x.m.away_display, winner === 'away', false)}
			<div class="min-w-0 text-right leading-tight">
				{#if x.live}<LiveBadge />{/if}
				<p class="truncate text-[1.1em] font-bold">{x.m.field?.name ?? ''}</p>
				<p class="truncate text-[0.85em] text-muted">{x.m.decides_place ? t('ts.places', { a: x.m.decides_place, b: x.m.decides_place + 1 }) : (x.m.group?.name ?? x.m.round_label)}</p>
			</div>
		</li>
	{/each}
</ul>
