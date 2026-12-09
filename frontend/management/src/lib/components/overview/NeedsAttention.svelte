<script lang="ts">
	import { TriangleAlert, ArrowRight, CircleCheck } from '@lucide/svelte';
	import { t } from '#lib/i18n.svelte.ts';
	import type { Overview } from '#lib/overview.ts';
	import type { ShopStatus } from '#lib/shop-orders.ts';

	let { overview, noTypeCount = null, shopStatus = null, shopHref = '/shop', registrationClosed = false }: { overview: Overview; noTypeCount?: number | null; shopStatus?: ShopStatus | null; shopHref?: string; registrationClosed?: boolean } = $props();
	const k = $derived(overview.kpis!);
	// One shop item for both ways to order: members and the public store.
	const shopIssue = $derived.by(() => {
		if (!shopStatus) return null;
		const members = !shopStatus.open;
		const visitors = !shopStatus.public_open;
		const which = members && visitors ? 'both' : members ? 'members' : visitors ? 'public' : null;
		return which ? { title: t(`overview.attention.shop_closed_${which}`), sub: t(`overview.attention.shop_closed_${which}_sub`) } : null;
	});
	const plural = (n: number, key: string) => t(n === 1 ? `overview.attention.${key}_one` : `overview.attention.${key}`, { n });
	const items = $derived(
		[
			// The shop being closed (for members, the public store or both) is the most visible issue: red, first.
			...(shopIssue ? [{ n: 1, key: 'shop_closed', title: shopIssue.title, sub: shopIssue.sub, href: shopHref, action: t('overview.attention.shop_action'), tint: 'bg-danger' }] : []),
			...(registrationClosed ? [{ n: 1, key: 'registration_closed', title: t('overview.attention.registration_closed'), sub: t('overview.attention.registration_closed_sub'), href: '/settings/registration', action: t('overview.attention.shop_action'), tint: 'bg-danger' }] : []),
			{ n: k.teams_without_coach, key: 'no_coach', href: '/teams?coach=none', action: t('overview.attention.assign'), tint: 'bg-warn' },
			{ n: k.awaiting_approval, key: 'awaiting', href: '/members?kind=member&status=pending', action: t('overview.attention.review'), tint: 'bg-warn' },
			{ n: k.documents_to_review ?? 0, key: 'docs', href: '/members?kind=all&documents=pending', action: t('overview.attention.review'), tint: 'bg-warn' },
			{ n: k.unrostered_members, key: 'unrostered', href: '/members?kind=member&team=none', action: t('overview.attention.review'), tint: 'bg-warn' },
			{ n: noTypeCount ?? 0, key: 'no_type', href: '/members?kind=none', action: t('overview.attention.review'), tint: 'bg-warn' }
		]
			.filter((i) => i.n > 0)
			.map((i) => ({ ...i, title: 'title' in i ? i.title : plural(i.n, i.key), sub: 'sub' in i ? i.sub : t(`overview.attention.${i.key}_sub`) }))
	);
</script>

<div class="card h-full">
	<div class="card-h"><TriangleAlert size={17} class="shrink-0" aria-hidden="true" /><h2>{t('overview.attention.title')}</h2></div>
	{#if !items.length}
		<p class="flex items-center gap-2 px-5 py-5 text-sm text-muted"><CircleCheck size={16} aria-hidden="true" /> {t('overview.attention.none')}</p>
	{:else}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
		<!-- From a fourth issue on the list scrolls instead of growing (three rows are about 13.5rem). -->
		<ul class="divide-y divide-line px-5 {items.length > 3 ? 'max-h-[13.5rem] overflow-y-auto' : ''}" tabindex={items.length > 3 ? 0 : undefined} aria-label={items.length > 3 ? t('overview.attention.title') : undefined}>
			{#each items as i (i.key)}
				<li>
					<a class="flex items-center gap-4 py-3 hover:bg-surface" href={i.href}>
						<span class="h-10 w-1 shrink-0 rounded-full {i.tint}"></span>
						<span class="min-w-0 flex-1">
							<span class="block font-semibold {i.key === 'shop_closed' || i.key === 'registration_closed' ? 'text-danger' : 'text-ink'}">{i.title}</span>
							<span class="block text-sm text-muted">{i.sub}</span>
						</span>
						<span class="btn btn-outline btn-sm gap-1">{i.action} <ArrowRight size={14} aria-hidden="true" /></span>
					</a>
				</li>
			{/each}
		</ul>
	{/if}
</div>
