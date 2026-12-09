<script lang="ts">
	import { CircleAlert, CircleCheck } from '@lucide/svelte';
	import { t } from '#lib/i18n.svelte.ts';

	let { data, children } = $props();
	const status = $derived(data.shopStatus);
	// One bar for both ways to order, so it is always clear whether members and the public can order right now.
	const parts = $derived(
		status
			? [
					{ key: 'members', label: t('shop.banner.members'), open: status.open, message: status.message, hint: t(status.open ? 'shop.banner.open_sub' : 'shop.banner.closed_sub') },
					{ key: 'public', label: t('shop.banner.public'), open: status.public_open, message: status.public_message, hint: t(status.public_open ? 'shop.banner.public_open_sub' : 'shop.banner.public_closed_sub') }
				]
			: []
	);
	const anyClosed = $derived(parts.some((part) => !part.open));
</script>

<!-- Full-bleed strip under the page header, so it is clear to everyone working in the shop who can order right now.
     The -mt-6/mb-2 pair lines up with the full-bleed list pages (-my-6) so their filter bar sits directly under it. -->
{#if parts.length}
	<div role="status" class="-mx-7 -mt-6 mb-2 flex flex-wrap items-center gap-x-8 gap-y-1 border-b px-7 py-2 text-sm {anyClosed ? 'border-danger-border bg-danger-bg' : 'border-ok-border bg-ok-bg'}">
		{#each parts as part (part.key)}
			<span class="inline-flex min-w-0 flex-wrap items-center gap-x-2" title={part.hint}>
				{#if part.open}<CircleCheck size={16} class="shrink-0 text-ok-text" aria-hidden="true" />{:else}<CircleAlert size={16} class="shrink-0 text-danger" aria-hidden="true" />{/if}
				<strong class="font-display tracking-[.06em] text-ink uppercase">{part.label}</strong>
				<strong class="font-display tracking-[.06em] uppercase {part.open ? 'text-ok-text' : 'text-danger'}">{part.open ? t('shop.set.status_open') : t('shop.set.status_closed')}</strong>
				{#if part.message}<span class="font-semibold text-ink">“{part.message}”</span>{/if}
			</span>
		{/each}
		{#if data.me?.can_manage_shop_orders}<a class="btn btn-outline btn-sm ml-auto {anyClosed ? 'btn-error' : ''}" href="/shop/settings">{t('shop.banner.settings')}</a>{/if}
	</div>
{/if}
{@render children()}
