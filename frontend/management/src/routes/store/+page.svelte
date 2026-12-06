<script lang="ts">
	import { Clock, Package, Paperclip, Search, ShoppingBag } from '@lucide/svelte';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import Alert from '#lib/components/Alert.svelte';
	import Sheet from '#lib/components/portal/Sheet.svelte';
	import { formatDay, parseIsoDate } from '#lib/events/types.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import { api } from '#lib/management-api.ts';
	import { money } from '#lib/shop.ts';
	import { CART_KEY, MAX_LINES, orderLines, type StoreCartLine, type StoreCatalog, type StoreOrderCreated, type StoreProduct } from '#lib/store-public.ts';
	import { pageTitle } from '#lib/title.svelte.ts';

	let { data } = $props();
	let updatedCatalog = $state<StoreCatalog | null>(null);
	const catalog = $derived(updatedCatalog ?? data.catalog);
	let q = $state('');
	let category = $state('');
	const categories = $derived([...new Set(catalog.products.map((item) => item.category).filter(Boolean))].sort((a, b) => a.localeCompare(b)));
	const products = $derived(catalog.products.filter((item) =>
		(!category || item.category === category) && (!q.trim() || `${item.name} ${item.description}`.toLocaleLowerCase().includes(q.trim().toLocaleLowerCase()))
	));

	type Draft = { variant: string; quantity: number; name: string; number: string };
	const defaultDraft = (product: StoreProduct): Draft => ({
		variant: product.variants.length === 1 && product.variants[0].in_stock ? product.variants[0].id : '',
		quantity: 1, name: '', number: ''
	});
	// A product with nothing to choose goes straight into the cart; otherwise "Choose" opens its options in a dialog.
	const needsOptions = (product: StoreProduct) => product.variants.length > 1 || (product.variants.length === 1 && !product.variants[0].in_stock) || product.personalization_enabled;
	let busy = $state(false);
	let choosing = $state<StoreProduct | null>(null);
	let draft = $state<Draft>({ variant: '', quantity: 1, name: '', number: '' });
	let optionsDialog = $state<HTMLDialogElement>();
	let cartOpen = $state(false);
	const chosenVariant = $derived(choosing?.variants.find((item) => item.id === draft.variant));
	const canAdd = $derived(!!choosing && !busy && choosing.in_stock && (!choosing.variants.length || !!chosenVariant?.in_stock) && Number.isInteger(draft.quantity) && draft.quantity >= 1 && draft.quantity <= 999);
	function choose(product: StoreProduct) {
		if (!needsOptions(product)) {
			addLine(product, defaultDraft(product));
			return;
		}
		choosing = product;
		draft = defaultDraft(product);
		optionsDialog?.showModal();
	}
	const nextWindow = $derived(
		catalog.products
			.map((item) => item.next_ordering_window)
			.filter((item): item is NonNullable<typeof item> => !!item)
			.sort((a, b) => a.deadline.localeCompare(b.deadline))[0] ?? null
	);

	let cart = $state<StoreCartLine[]>([]);
	let discount = $state('');
	let buyerName = $state('');
	let buyerEmail = $state('');
	let website = $state(''); // honeypot: people leave it empty
	let checkoutId = $state('');
	let restored = $state(false);
	let cartError = $state('');
	let fieldErrors = $state<Record<string, string>>({});
	const subtotal = $derived(cart.reduce((sum, line) => sum + Number(line.unit_price) * line.quantity, 0));
	const count = $derived(cart.reduce((sum, line) => sum + line.quantity, 0));
	const productById = $derived(new Map(catalog.products.map((product) => [product.id, product])));
	const label = (line: { name: string; variant: string }) => [line.name, line.variant].filter(Boolean).join(' · ');
	const itemsText = (n: number) => t(n === 1 ? 'portal.shop.item_one' : 'portal.shop.items', { n });
	const calendarDay = (value: string) => formatDay(parseIsoDate(value) ?? value);

	onMount(() => {
		try {
			const saved = JSON.parse(localStorage.getItem(CART_KEY) ?? 'null');
			if (Array.isArray(saved?.cart)) {
				cart = saved.cart.filter((item: StoreCartLine) => item && typeof item.id === 'string' && typeof item.product_id === 'string' && Number.isFinite(Number(item.unit_price)) && Number.isInteger(item.quantity) && item.quantity >= 1 && item.quantity <= 999).slice(0, MAX_LINES);
				discount = typeof saved.discount === 'string' ? saved.discount : '';
				checkoutId = typeof saved.checkoutId === 'string' ? saved.checkoutId : '';
				buyerName = typeof saved.name === 'string' ? saved.name : '';
				buyerEmail = typeof saved.email === 'string' ? saved.email : '';
			}
		} catch {
			// The cart stays usable when local storage is unavailable.
		}
		restored = true;
	});

	$effect(() => {
		if (!restored) return;
		try {
			localStorage.setItem(CART_KEY, JSON.stringify({ cart, discount, checkoutId, name: buyerName, email: buyerEmail }));
		} catch {
			// A visit can still check out its in-memory cart.
		}
	});

	function updateCart(lines: StoreCartLine[]) {
		cart = lines;
		checkoutId = '';
		cartError = '';
	}

	function addLine(product: StoreProduct, choice: Draft) {
		if (cart.length >= MAX_LINES) {
			cartError = t('portal.shop.cart_full');
			return;
		}
		const variant = product.variants.find((item) => item.id === choice.variant);
		if (!product.in_stock || (product.variants.length && !variant?.in_stock) || !Number.isInteger(choice.quantity) || choice.quantity < 1 || choice.quantity > 999) return;
		updateCart([...cart, {
			id: crypto.randomUUID(),
			name: product.name,
			variant: variant?.name ?? '',
			product_id: product.id,
			variant_id: variant?.id ?? null,
			quantity: choice.quantity,
			unit_price: variant?.effective_price ?? product.price,
			ordering_deadline: product.next_ordering_window?.deadline ?? null,
			estimated_delivery: product.next_ordering_window?.estimated_delivery ?? null,
			personalization_name: choice.name.trim(),
			personalization_number: choice.number.trim()
		}]);
	}
	function addChosen() {
		if (!choosing || !canAdd) return;
		addLine(choosing, draft);
		optionsDialog?.close();
	}

	function currentLine(line: StoreCartLine) {
		const product = productById.get(line.product_id);
		const variant = product?.variants.find((item) => item.id === line.variant_id);
		if (!product?.in_stock || (product.variants.length && !variant?.in_stock) || (line.variant_id && !variant)) return null;
		return {
			...line,
			name: product.name,
			variant: variant?.name ?? '',
			unit_price: variant?.effective_price ?? product.price,
			ordering_deadline: product.next_ordering_window?.deadline ?? null,
			estimated_delivery: product.next_ordering_window?.estimated_delivery ?? null
		};
	}

	const stale = $derived(catalog.open && cart.some((line) => {
		const current = currentLine(line);
		return current && (current.unit_price !== line.unit_price || current.ordering_deadline !== line.ordering_deadline || current.estimated_delivery !== line.estimated_delivery);
	}));
	const unavailable = $derived(catalog.open && cart.some((line) => !currentLine(line)));

	async function refresh() {
		const refreshed = await api<StoreCatalog>('GET', '/public/store');
		if (refreshed.ok && refreshed.data) updatedCatalog = refreshed.data;
	}

	async function checkout(event: SubmitEvent) {
		event.preventDefault();
		if (busy || !cart.length || stale || unavailable || !catalog.open) return;
		busy = true;
		cartError = '';
		fieldErrors = {};
		checkoutId ||= crypto.randomUUID();
		const result = await api<StoreOrderCreated>('POST', '/public/store/orders', {
			body: {
				checkout_id: checkoutId,
				name: buyerName.trim(),
				email: buyerEmail.trim(),
				lines: orderLines(cart),
				discount_code: discount.trim(),
				return_url: '/store',
				website
			}
		});
		if (result.ok && result.data) {
			const token = result.data.token;
			updateCart([]);
			discount = '';
			await goto(`/store/order/${encodeURIComponent(token)}?placed=1`);
			return;
		}
		if (result.code === 'store_closed' || result.code === 'cart_changed' || result.code === 'insufficient_stock') {
			await refresh();
			cartError = t(`store.err.${result.code}`);
		} else if (result.status === 429 || result.code === 'rate_limited') {
			cartError = t('store.err.rate_limited');
		} else if (result.status === 0) {
			cartError = t('reg.err.network');
		} else if (Object.keys(result.fields).length) {
			fieldErrors = result.fields;
			cartError = result.fields.discount_code || result.fields.email || result.fields.name || Object.values(result.fields)[0] || t('reg.err.fix');
		} else {
			cartError = result.message || t('common.error.generic');
		}
		busy = false;
	}
</script>

{#snippet cartPanel()}
	<div class="card-h"><ShoppingBag size={17} aria-hidden="true" /><h2>{t('portal.shop.cart')}</h2>{#if cart.length}<span class="badge badge-sm badge-outline ml-auto">{itemsText(count)}</span>{/if}</div>
	{#if cartError}<div class="p-4 pb-0"><Alert kind="error">{cartError}</Alert></div>{/if}
	{#if cart.length}
		<form onsubmit={checkout}>
			<ul class="divide-y divide-rule">
				{#each cart as line (line.id)}
					{@const image = productById.get(line.product_id)?.image_url}
					<li class="flex items-start gap-3 px-4 py-3">
						{#if image}<img class="size-14 shrink-0 rounded object-cover" src={image} alt="" />{:else}<div class="grid size-14 shrink-0 place-items-center rounded bg-subhead text-dim"><Package size={20} aria-hidden="true" /></div>{/if}
						<div class="min-w-0 flex-1">
							<p class="font-semibold text-ink">{line.name}</p>
							<p class="text-xs text-muted">{[line.variant, [line.personalization_number && '#' + line.personalization_number, line.personalization_name].filter(Boolean).join(' ')].filter(Boolean).join(' · ')}</p>
							{#if catalog.open && !currentLine(line)}<p class="text-xs text-danger">{t('portal.shop.line_unavailable')}</p>{/if}
							<div class="mt-1.5 flex items-center gap-3">
								<span class="inline-flex items-center overflow-hidden rounded-full border border-line text-sm">
									<button type="button" class="grid size-8 place-items-center hover:bg-subhead disabled:opacity-40" disabled={busy || line.quantity <= 1} aria-label={t('portal.shop.quantity_for', { name: label(line) })} onclick={() => updateCart(cart.map((item) => item.id === line.id ? { ...item, quantity: item.quantity - 1 } : item))}>−</button>
									<span class="min-w-6 text-center font-semibold tabular-nums">{line.quantity}</span>
									<button type="button" class="grid size-8 place-items-center hover:bg-subhead disabled:opacity-40" disabled={busy || line.quantity >= 999} aria-label={t('portal.shop.quantity_for', { name: label(line) })} onclick={() => updateCart(cart.map((item) => item.id === line.id ? { ...item, quantity: item.quantity + 1 } : item))}>+</button>
								</span>
								<button type="button" class="link text-xs" disabled={busy} aria-label={t('portal.shop.remove', { name: label(line) })} onclick={() => updateCart(cart.filter((item) => item.id !== line.id))}>{t('portal.shop.remove_short')}</button>
							</div>
						</div>
						<b class="font-mono text-ink tabular-nums">{money(Number(line.unit_price) * line.quantity)}</b>
					</li>
				{/each}
			</ul>
			<div class="grid gap-3 border-t border-line p-4">
				{#if stale}
					<Alert kind="warning">{t('portal.shop.changed')}</Alert>
					<button class="btn btn-outline" type="button" onclick={() => updateCart(cart.map((item) => currentLine(item) ?? item))}>{t('portal.shop.update')}</button>
				{/if}
				{#if catalog.open}
					<label class="grid gap-1 text-sm font-semibold">{t('store.name')}
						<input class="input w-full font-normal {fieldErrors.name ? 'input-error' : ''}" name="name" autocomplete="name" required maxlength="200" disabled={busy} bind:value={buyerName} />
						{#if fieldErrors.name}<span class="text-xs font-normal text-error">{fieldErrors.name}</span>{/if}
					</label>
					<label class="grid gap-1 text-sm font-semibold">{t('store.email')}
						<input class="input w-full font-normal {fieldErrors.email ? 'input-error' : ''}" type="email" name="email" autocomplete="email" inputmode="email" required maxlength="254" disabled={busy} bind:value={buyerEmail} />
						{#if fieldErrors.email}<span class="text-xs font-normal text-error">{fieldErrors.email}</span>{/if}
					</label>
					<label class="flex items-center gap-2"><span class="sr-only">{t('shop.orders.new.discount_code')}</span>
						<input class="input w-full" placeholder={t('shop.orders.new.discount_code')} disabled={busy} maxlength="255" value={discount} oninput={(e) => { discount = e.currentTarget.value; checkoutId = ''; }} />
					</label>
					<div class="absolute -left-[9999px] h-0 w-0 overflow-hidden" aria-hidden="true"><label>Website <input type="text" name="website" tabindex="-1" autocomplete="off" bind:value={website} /></label></div>
				{/if}
				<div class="flex justify-between text-sm"><span class="text-muted">{t('portal.shop.estimate')}</span><b class="font-mono text-ink tabular-nums">{money(subtotal)}</b></div>
				<button class="btn btn-primary w-full" type="submit" disabled={busy || !restored || !catalog.open || stale || unavailable || !buyerName.trim() || !buyerEmail.trim()}>{t('portal.shop.place')}</button>
				<p class="text-xs text-muted">{t('store.confirm_note')}</p>
			</div>
		</form>
	{:else}
		<p class="p-4 text-sm text-muted">{t('portal.shop.empty')}</p>
	{/if}
{/snippet}

<svelte:head>
	<title>{pageTitle(t('store.title'))}</title>
</svelte:head>

<div class="grid w-full min-w-0 gap-4 sm:gap-5">
	{#if !catalog.open}
		<Alert kind="warning">{catalog.closed_message || t('store.closed')}</Alert>
	{/if}

	<div class="grid items-start gap-5 md:grid-cols-[minmax(0,2fr)_minmax(17rem,1fr)] xl:grid-cols-[minmax(0,1fr)_22rem]">
		<div class="grid min-w-0 gap-5">
			{#if catalog.open}
				{#if nextWindow}
					<p class="flex items-center gap-2 rounded-box border border-info-border bg-info-bg px-4 py-2.5 text-sm text-info-text"><Clock size={16} class="shrink-0" aria-hidden="true" /><span>{t('shop.window.summary', { deadline: calendarDay(nextWindow.deadline), estimated_delivery: calendarDay(nextWindow.estimated_delivery) })}</span></p>
				{/if}
				<div class="flex flex-wrap items-center gap-2">
					{#if categories.length}
						<div class="flex flex-wrap gap-2" role="group" aria-label={t('portal.shop.all_categories')}>
							<button type="button" class="portal-person compact text" aria-pressed={category === ''} onclick={() => (category = '')}>{t('portal.shop.all_categories')}</button>
							{#each categories as name (name)}<button type="button" class="portal-person compact text" aria-pressed={category === name} onclick={() => (category = name)}>{name}</button>{/each}
						</div>
					{/if}
					<label class="relative ml-auto w-full sm:w-64">
						<Search size={14} aria-hidden="true" class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-dim" />
						<input class="input w-full pl-9" type="search" placeholder={t('portal.shop.search')} aria-label={t('portal.shop.search')} bind:value={q} />
					</label>
				</div>
				<div class="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-3">
					{#each products as product (product.id)}
						<article class="card flex flex-col overflow-hidden">
							{#if product.image_url}
								<img class="aspect-4/3 w-full object-cover" src={product.image_url} alt="" loading="lazy" />
							{:else}
								<div class="grid aspect-4/3 place-items-center bg-subhead text-dim"><Package size={32} aria-hidden="true" /></div>
							{/if}
							<div class="flex flex-1 flex-col justify-between gap-2 p-2.5 sm:gap-3 sm:p-3.5">
								<div class="grid gap-1">
									<h3 class="text-sm font-semibold text-ink sm:text-base">{product.name}</h3>
									{#if product.description}<p class="line-clamp-2 hidden text-xs whitespace-pre-line text-muted sm:block">{product.description}</p>{/if}
									{#if product.variants.length > 1}<p class="text-xs text-muted">{t('portal.shop.options_n', { n: product.variants.length })}</p>{/if}
								</div>
								<div class="flex flex-wrap items-center gap-x-2 gap-y-1.5">
									<span class="font-display text-lg font-extrabold text-ink tabular-nums sm:text-xl">{money(product.price)}</span>
									{#if product.in_stock}
										<button class="btn btn-primary btn-sm ml-auto max-sm:w-full" type="button" disabled={busy} onclick={() => choose(product)}>{needsOptions(product) ? t('portal.shop.choose') : t('portal.shop.add')}</button>
									{:else}
										<span class="badge badge-outline ml-auto">{t('shop.out_of_stock')}</span>
									{/if}
								</div>
							</div>
						</article>
					{:else}
						<p class="col-span-2 text-sm text-muted xl:col-span-3">{t('portal.shop.no_products')}</p>
					{/each}
				</div>
			{/if}
		</div>

		{#if catalog.open || cart.length}
			<section class="card hidden scroll-mt-44 md:block xl:sticky xl:top-4 xl:scroll-mt-20" id="cart" aria-live="polite">
				{@render cartPanel()}
			</section>
		{/if}
	</div>
</div>

{#if cart.length}
	<div class="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-paper p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] md:hidden"><button type="button" class="btn btn-primary min-h-12 w-full justify-between" onclick={() => (cartOpen = true)}><span>{t('portal.shop.view_basket')} · {itemsText(count)}</span><span>{money(String(subtotal))}</span></button></div>
	<div class="h-[4.75rem] md:hidden" aria-hidden="true"></div>
{/if}

<!-- On a phone the basket slides up from the bottom instead of sitting at the end of the page. -->
<div class="md:hidden"><Sheet open={cartOpen && cart.length > 0} title={t('portal.shop.cart')} onclose={() => (cartOpen = false)}><div class="card mx-3 mb-3" aria-live="polite">{@render cartPanel()}</div></Sheet></div>

<dialog bind:this={optionsDialog} class="portal-modal portal-modal-sheet" aria-label={choosing?.name ?? t('portal.shop.options')} onclose={() => (choosing = null)} onclick={(e) => { if (e.target === optionsDialog) optionsDialog?.close(); }}>
	{#if choosing}
		{@const product = choosing}
		<form class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-4 p-4 sm:p-5" onsubmit={(e) => { e.preventDefault(); addChosen(); }}>
			<div class="flex items-start gap-3">
				{#if product.image_url}<img class="size-16 shrink-0 rounded object-cover" src={product.image_url} alt="" />{:else}<div class="grid size-16 shrink-0 place-items-center rounded bg-subhead text-dim"><Package size={24} aria-hidden="true" /></div>{/if}
				<div class="min-w-0 flex-1"><h2 class="font-display text-xl font-extrabold text-ink uppercase">{product.name}</h2>{#if product.description}<p class="line-clamp-3 text-sm whitespace-pre-line text-muted">{product.description}</p>{/if}</div>
				<b class="shrink-0 font-display text-xl text-ink tabular-nums">{money(chosenVariant?.effective_price ?? product.price)}</b>
			</div>
			{#if product.variants.length}
				<label class="grid min-w-0 gap-1 text-sm font-semibold">{t('portal.shop.option')}
					<select class="select w-full font-normal" bind:value={draft.variant} required>
						<option value="" disabled>{t('portal.shop.option')}</option>
						{#each product.variants as item (item.id)}<option value={item.id} disabled={!item.in_stock}>{item.name} · {money(item.effective_price)}{!item.in_stock ? ` · ${t('shop.out_of_stock')}` : ''}</option>{/each}
					</select>
				</label>
			{/if}
			{#if product.personalization_enabled}
				<div class="grid gap-3 sm:grid-cols-2">
					<label class="grid gap-1 text-sm font-semibold">{t('shop.orders.line.pers_name')}<input class="input w-full font-normal" maxlength="100" bind:value={draft.name} /></label>
					<label class="grid gap-1 text-sm font-semibold">{t('shop.orders.line.pers_number')}<input class="input w-full font-normal" maxlength="20" bind:value={draft.number} /></label>
				</div>
			{/if}
			{#if product.next_ordering_window}
				<p class="flex items-center gap-2 rounded-box border border-info-border bg-info-bg px-3 py-2 text-xs text-info-text"><Clock size={14} class="shrink-0" aria-hidden="true" />{t('shop.window.summary', { deadline: calendarDay(product.next_ordering_window.deadline), estimated_delivery: calendarDay(product.next_ordering_window.estimated_delivery) })}</p>
			{/if}
			{#each product.files as file (file.url)}<a href={file.url} class="flex w-fit items-center gap-1.5 text-xs text-muted hover:text-ink" target="_blank" rel="noopener"><Paperclip size={13} aria-hidden="true" />{file.title}</a>{/each}
			<div class="flex flex-wrap items-center gap-x-3 gap-y-3 border-t border-line pt-4">
				<label class="flex items-center gap-2 text-sm font-semibold">{t('portal.shop.quantity')}<input class="input w-20 font-normal" type="number" min="1" max="999" step="1" bind:value={draft.quantity} /></label>
				<span class="hidden flex-1 sm:block"></span>
				<button class="btn btn-outline max-sm:flex-1" type="button" onclick={() => optionsDialog?.close()}>{t('common.cancel')}</button>
				<button class="btn btn-primary max-sm:flex-1" type="submit" disabled={!canAdd}>{t('portal.shop.add')}</button>
			</div>
		</form>
	{/if}
</dialog>
