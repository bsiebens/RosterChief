<script lang="ts">
	import ClubCrest from '#lib/components/ClubCrest.svelte';
	import { t } from '#lib/i18n.svelte.ts';
	import type { ScreenTableDoc } from '#lib/tournaments-screen.ts';

	/** A standings table (or the final ranking) on a venue screen: equal lines, so the page always fits. Two tables share a page with ten
	 *  lines each; one on its own (`big`) takes the whole screen, with larger text and at least eight lines. */
	let { table, big = false }: { table: ScreenTableDoc; big?: boolean } = $props();
	const lines = $derived(big ? Math.max(8, 'rows' in table ? table.rows.length : table.final.length) : 10);
	const stats = 'w-[2.1em] shrink-0 text-right font-mono text-[1.1em] tabular-nums';
</script>

<section class="flex min-h-0 flex-col overflow-hidden rounded-xl bg-white text-ink {big ? 'text-[1.35em]' : ''}">
	<header class="flex items-center gap-[0.6em] border-b-2 border-ink px-[1vw] py-[0.6vh]">
		<h2 class="min-w-0 flex-1 truncate font-display text-[1.4em] font-extrabold tracking-[.06em] uppercase">{'final' in table ? t('ts.final_standings') : table.title}</h2>
		{#if 'rows' in table}
			{#each ['played', 'won', 'drawn', 'lost', 'gd', 'pts'] as col (col)}<span class="{stats} text-muted">{t(`tp.col.${col}`)}</span>{/each}
		{/if}
	</header>
	<ol class="grid min-h-0 flex-1 grid-cols-1" style="grid-template-rows:repeat({lines}, minmax(0, 1fr))">
		{#if 'rows' in table}
			{#each table.rows as r (r.team.id)}
				<li class="flex items-center gap-[0.6em] border-b border-rule px-[1vw]">
					<span class="w-[1.6em] shrink-0 font-mono text-[1.1em] text-muted">{r.rank}</span>
					<ClubCrest name={r.team.name} logoUrl={r.team.logo_url} size={big ? 44 : 30} bg={r.team.primary_color || undefined} />
					<span class="min-w-0 flex-1 truncate font-display text-[1.45em] font-bold">{r.team.name}</span>
					<span class={stats}>{r.played}</span><span class={stats}>{r.won}</span><span class={stats}>{r.drawn}</span><span class={stats}>{r.lost}</span>
					<span class={stats}>{r.goal_diff > 0 ? '+' : ''}{r.goal_diff}</span>
					<span class="{stats} font-bold">{r.points}</span>
				</li>
			{/each}
		{:else}
			{#each table.final as r (r.rank)}
				<li class="flex items-center gap-[0.8em] border-b border-rule px-[1vw]">
					<span class="w-[2em] shrink-0 font-display text-[1.6em] font-extrabold {r.rank <= 3 ? 'text-club' : 'text-muted'}">{r.rank}</span>
					{#if r.team}<ClubCrest name={r.team.name} logoUrl={r.team.logo_url} size={big ? 48 : 34} bg={r.team.primary_color || undefined} /><span class="min-w-0 truncate font-display text-[1.6em] font-bold">{r.team.name}</span>{/if}
				</li>
			{/each}
		{/if}
	</ol>
</section>
