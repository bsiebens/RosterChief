<script lang="ts">
	import { invalidateAll } from '$app/navigation';
	import GameScreen from '#lib/components/tournaments/GameScreen.svelte';
	import { statusPill } from '#lib/components/tournaments/headerBadge.svelte';
	import { usePageHeader } from '#lib/header.svelte.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import { pageTitle } from '#lib/title.svelte.ts';
	import { TBASE } from '#lib/tournaments.svelte.ts';

	let { data } = $props();
	const tn = $derived(data.tournament);

	usePageHeader(() => ({ badge: statusPill, title: tn.name, context: t('tn.game.title') }));
</script>

<svelte:head><title>{pageTitle(t('tn.game.title'))}</title></svelte:head>

{#key data.matchId}
	<GameScreen
		game={data.game}
		matchId={data.matchId}
		error={data.error}
		clockDirection={tn.clock_direction}
		canOperate={tn.can_operate}
		canReopen={tn.can_operate}
		prefix="/tournaments"
		refresh={invalidateAll}
		backHref="{TBASE}/{tn.id}/scores"
		gameHref={(id) => `${TBASE}/${tn.id}/matches/${id}`}
	/>
{/key}
