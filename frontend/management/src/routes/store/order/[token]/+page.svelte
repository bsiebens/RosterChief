<script lang="ts">
	import { CircleCheck, CreditCard, Wallet } from '@lucide/svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import Alert from '#lib/components/Alert.svelte';
	import { formatDay } from '#lib/events/types.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import { api } from '#lib/management-api.ts';
	import { money } from '#lib/shop.ts';
	import type { StoreOrder } from '#lib/store-public.ts';
	import { pageTitle } from '#lib/title.svelte.ts';

	let { data } = $props();
	const order = $derived<StoreOrder>(data.order);
	const placed = $derived(page.url.searchParams.get('placed') === '1');
	const cancelled = $derived(order.fulfillment_status === 'cancelled');
	const unpaid = $derived(!['paid', 'refunded'].includes(order.payment_status) && !cancelled);
	const statusText = (status: string) => t(['in_production', 'completed'].includes(status) ? `portal.shop.${status}` : `shop.orders.fulfillment.${status}`);
	let busy = $state(false);
	let error = $state('');
	let noProvider = $state(false);

	/** Ask for a fresh payment link (the provider returns here afterwards), then leave for the payment page. */
	async function pay() {
		if (busy) return;
		busy = true;
		error = '';
		const res = await api<{ payment_url: string }>('POST', `/public/store/orders/${encodeURIComponent(data.token)}/pay`, { body: { return_url: `/store/order/${encodeURIComponent(data.token)}` } });
		if (res.ok && res.data?.payment_url) {
			location.href = res.data.payment_url;
			return;
		}
		if (res.code === 'no_provider') noProvider = true;
		else if (res.code === 'already_paid') location.reload();
		else error = res.status === 429 || res.code === 'rate_limited' ? t('store.err.rate_limited') : res.status === 0 ? t('reg.err.network') : res.message || t('common.error.generic');
		busy = false;
	}

	// The "just placed" banner shows once: a reload of the private link drops the flag.
	// svelte-ignore state_referenced_locally
	const showPlaced = placed;
	onMount(() => {
		if (placed) history.replaceState(history.state, '', page.url.pathname);
	});
</script>

<svelte:head>
	<title>{pageTitle(t('store.order.title', { number: order.number }))}</title>
	<meta name="robots" content="noindex, nofollow" />
</svelte:head>

<div class="mx-auto grid w-full max-w-2xl gap-4">
	{#if showPlaced}<Alert kind="success" title={t('store.order.thanks')}>{t('portal.shop.placed', { number: order.number })} {t('store.order.saved_link')}</Alert>{/if}

	<section class="card card-body gap-4">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0">
				<p class="font-mono text-xs tracking-[.12em] text-muted uppercase">{t('store.order.kicker')}</p>
				<h2 class="font-display text-2xl font-extrabold text-ink uppercase">{order.number}</h2>
				<p class="text-sm text-muted">{formatDay(order.created)}</p>
			</div>
			<div class="flex flex-wrap items-center gap-1.5">
				<span class="badge {cancelled ? 'badge-error' : ['delivered', 'completed'].includes(order.fulfillment_status) ? 'badge-success' : order.fulfillment_status === 'ready_for_pickup' ? 'badge-warning' : 'badge-info'}">{statusText(order.fulfillment_status)}</span>
				{#if !cancelled}<span class="badge {order.payment_status === 'paid' ? 'badge-success' : order.payment_status === 'refunded' ? 'badge-info' : 'badge-warning'}">{t(`shop.orders.payment.${order.payment_status}`)}</span>{/if}
			</div>
		</div>

		<ul class="grid gap-1.5 border-t border-line pt-3 text-sm">
			{#each order.lines as line, index (line.id ?? index)}
				<li class="flex justify-between gap-3"><span class="text-ink">{line.quantity} × {[line.name, line.variant].filter(Boolean).join(' · ')}</span><span class="font-mono tabular-nums">{money(line.amount)}</span></li>
			{/each}
		</ul>
		<dl class="grid grid-cols-[1fr_auto] gap-1 border-t border-line pt-3">
			<dt class="font-semibold text-ink">{t('shop.orders.total')}</dt><dd class="font-mono font-semibold text-ink tabular-nums">{money(order.total)}</dd>
		</dl>
	</section>

	{#if unpaid}
		<section class="card card-body gap-3" aria-live="polite">
			<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><CreditCard size={16} class="shrink-0" aria-hidden="true" /> {t('store.order.pay_title')}</h2>
			{#if error}<Alert kind="error">{error}</Alert>{/if}
			{#if noProvider}
				<Alert kind="info">{t('store.order.no_provider')}</Alert>
			{:else if order.payment_url}
				<p class="text-sm text-muted">{t('store.order.pay_help')}</p>
				<a class="btn btn-primary w-full sm:w-fit" href={order.payment_url}>{t('store.order.pay', { amount: money(order.total) })}</a>
			{:else}
				<p class="text-sm text-muted">{t('store.order.pay_help')}</p>
				<button class="btn btn-primary w-full sm:w-fit" type="button" disabled={busy} onclick={pay}>{t('store.order.pay', { amount: money(order.total) })}</button>
			{/if}
			{#if data.paymentInstructions}
				<div class="rounded-box border border-line bg-paper px-3 py-2 text-sm"><p class="mb-1 flex items-center gap-1.5 font-mono text-[11px] tracking-[.14em] text-muted uppercase"><Wallet size={13} aria-hidden="true" />{t('portal.pay_how')}</p><p class="whitespace-pre-line">{data.paymentInstructions}</p></div>
			{/if}
		</section>
	{:else if order.payment_status === 'paid'}
		<Alert kind="success"><span class="inline-flex items-center gap-1.5"><CircleCheck size={14} aria-hidden="true" />{t('store.order.paid')}</span></Alert>
	{/if}

	<a class="link w-fit text-sm" href="/store">{t('store.back')}</a>
</div>
