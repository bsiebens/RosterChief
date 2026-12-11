<script lang="ts">
	import { untrack } from 'svelte';
	import { enhance } from '$app/forms';
	import { page } from '$app/state';
	import { beforeNavigate } from '$app/navigation';
	import { Check, Code, Copy, CreditCard, Globe, FileText, PackageCheck, ReceiptText, Settings2, Store, Webhook, KeyRound, Save } from '@lucide/svelte';
	import Alert from '#lib/components/Alert.svelte';
	import Field from '#lib/components/Field.svelte';
	import ShopNumbering from '#lib/components/shop/ShopNumbering.svelte';
	import type { NumberingChanges } from '#lib/shop-orders.ts';
	import { usePageHeader } from '#lib/header.svelte.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import { pageTitle } from '#lib/title.svelte.ts';

	let { data, form } = $props();
	const s = $derived(data.settings);
	const formId = $props.id();

	// svelte-ignore state_referenced_locally
	let shopOpen = $state(data.settings.shop_open);
	// svelte-ignore state_referenced_locally
	let closedMessage = $state(data.settings.closed_message);
	// svelte-ignore state_referenced_locally
	let publicOpen = $state(data.settings.public_shop_open);
	// svelte-ignore state_referenced_locally
	let publicClosed = $state(data.settings.public_closed_message);
	// svelte-ignore state_referenced_locally
	let embedOrigins = $state(data.settings.embed_origins.join('\n'));
	// svelte-ignore state_referenced_locally
	let expiryDays = $state(data.settings.public_unpaid_expiry_days == null ? '' : String(data.settings.public_unpaid_expiry_days));
	// svelte-ignore state_referenced_locally
	let termsUrl = $state(data.settings.public_terms_url);
	// svelte-ignore state_referenced_locally
	let provider = $state(data.settings.payment_provider);
	// svelte-ignore state_referenced_locally
	let dueDays = $state(String(data.settings.invoice_due_days));
	// svelte-ignore state_referenced_locally
	let vatMode = $state<string>(data.settings.vat_mode);
	// svelte-ignore state_referenced_locally
	let pickupText = $state(data.settings.pickup_instructions);
	let numberingChanges = $state<NumberingChanges>({});
	let creds = $state<Record<string, string>>({});
	let clear = $state(false);
	let discards = $state(0); // remounts the numbering card, which keeps its own inputs
	function reset(stored: typeof data.settings) {
		shopOpen = stored.shop_open;
		closedMessage = stored.closed_message;
		publicOpen = stored.public_shop_open;
		publicClosed = stored.public_closed_message;
		embedOrigins = stored.embed_origins.join('\n');
		expiryDays = stored.public_unpaid_expiry_days == null ? '' : String(stored.public_unpaid_expiry_days);
		termsUrl = stored.public_terms_url;
		provider = stored.payment_provider;
		dueDays = String(stored.invoice_due_days);
		vatMode = stored.vat_mode;
		pickupText = stored.pickup_instructions;
		creds = {};
		clear = false;
	}
	// The stored settings came back after a save: start from them again (secrets are never returned, so the inputs empty).
	$effect(() => {
		const stored = data.settings;
		untrack(() => reset(stored));
	});
	function discard() {
		reset(data.settings);
		numberingChanges = {};
		discards += 1;
	}

	const info = $derived(s.providers.find((p) => p.key === provider) ?? null);
	const originList = $derived(embedOrigins.split('\n').map((o) => o.trim()).filter(Boolean));
	const expiryValue = $derived(expiryDays.trim() === '' ? null : Number(expiryDays));
	const entered = $derived(Object.fromEntries(Object.entries(creds).filter(([, v]) => v.trim())));
	const dirty = $derived(Object.keys(numberingChanges).length > 0 || shopOpen !== s.shop_open || closedMessage.trim() !== s.closed_message || publicOpen !== s.public_shop_open || publicClosed.trim() !== s.public_closed_message || originList.join('\n') !== s.embed_origins.join('\n') || expiryValue !== s.public_unpaid_expiry_days || termsUrl.trim() !== s.public_terms_url || provider !== s.payment_provider || Number(dueDays) !== s.invoice_due_days || vatMode !== s.vat_mode || pickupText.trim() !== s.pickup_instructions || Object.keys(entered).length > 0 || clear);
	const payload = $derived(
		JSON.stringify({
			shop_open: shopOpen,
			closed_message: closedMessage.trim(),
			public_shop_open: publicOpen,
			public_closed_message: publicClosed.trim(),
			embed_origins: originList,
			public_unpaid_expiry_days: expiryValue,
			public_terms_url: termsUrl.trim(),
			payment_provider: provider,
			invoice_due_days: Number(dueDays) || 0,
			vat_mode: vatMode,
			pickup_instructions: pickupText.trim(),
			...(Object.keys(numberingChanges).length ? { numbering: numberingChanges } : {}),
			// omit = keep, {} = clear, otherwise replace with what was typed
			...(clear ? { credentials: {} } : Object.keys(entered).length ? { credentials: entered } : {})
		})
	);

	let busy = $state(false);
	let leaving = $state(false);
	beforeNavigate(({ cancel, willUnload, from, to }) => {
		if (!dirty || leaving || busy) return;
		if (to && from && to.url.pathname === from.url.pathname && !willUnload) return;
		if (willUnload) cancel();
		else if (!confirm(t('shop.unsaved_confirm'))) cancel();
	});

	const errs = $derived(form && 'fields' in form ? ((form.fields as Record<string, string>) ?? {}) : {});
	const done = $derived(form && 'done' in form);
	const errorText = $derived(form && 'status' in form && form.status ? String(form.message || t('shop.err.failed')) : '');
	const websiteError = $derived(Boolean(errs.embed_origins || errs.public_unpaid_expiry_days || errs.public_terms_url));
	const webhook = (key: string) => `${page.url.origin}/api/v1/public/shop/payments/webhook/${key}`;

	const storeUrl = $derived(`${page.url.origin}/store`);
	let copied = $state(false);
	async function copyLink() {
		try {
			await navigator.clipboard.writeText(storeUrl);
			copied = true;
			setTimeout(() => (copied = false), 2000);
		} catch {
			copied = false;
		}
	}

	usePageHeader(() => ({ title: t('shop.set.title'), context: t('shop.set.context') }));
</script>

<svelte:window onbeforeunload={(e) => dirty && !leaving && e.preventDefault()} />
<svelte:head><title>{pageTitle(t('shop.set.title'))}</title></svelte:head>

<div class="grid gap-4">
	{#if done && !dirty}<Alert kind="success">{t('shop.saved')}</Alert>{/if}
	{#if errorText}<Alert kind="error" title={t('shop.save_failed')}>{errorText}</Alert>{/if}

	<div class="grid items-start gap-5 xl:grid-cols-3">
		<form
			id={formId}
			method="POST"
			action="?/save"
			class="grid content-start gap-5 lg:grid-cols-2 xl:col-span-2"
			use:enhance={() => {
				busy = true;
				leaving = true;
				return async ({ update }) => {
					await update({ reset: false });
					busy = false;
					leaving = false;
				};
			}}>
			<input type="hidden" name="payload" value={payload} />
			<section class="card card-body content-start gap-3">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><Store size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.card.availability')}</h2>
					<span class="badge {s.shop_open ? 'badge-success' : 'badge-warning'}">{s.shop_open ? t('shop.set.status_open') : t('shop.set.status_closed')}</span>
				</div>
				<label class="flex cursor-pointer items-start gap-3 rounded-lg border border-line p-3">
					<input type="checkbox" class="checkbox mt-0.5" bind:checked={shopOpen} />
					<span class="grid gap-0.5">
						<span class="text-sm font-semibold text-ink">{t('shop.set.open_label')}</span>
						<span class="text-xs text-muted">{t('shop.set.open_help')}</span>
					</span>
				</label>
				{#if !shopOpen || errs.closed_message}
					<div class="form-control w-full">
						<label class="label" for="{formId}-closed"><span class="label-text">{t('shop.set.closed_message')}</span></label>
						<textarea id="{formId}-closed" class="textarea textarea-bordered min-h-20 w-full" maxlength="2000" bind:value={closedMessage} aria-describedby="{formId}-closed-help"></textarea>
						<span id="{formId}-closed-help" class="label-text-alt mt-1 block {errs.closed_message ? 'text-error' : ''}">{errs.closed_message || t('shop.set.closed_message_help')}</span>
					</div>
				{/if}
			</section>
			<section class="card card-body card-hl content-start gap-3">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><Globe size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.card.public')}</h2>
					<span class="badge {s.public_shop_open ? 'badge-success' : 'badge-warning'}">{s.public_shop_open ? t('shop.set.status_open') : t('shop.set.status_closed')}</span>
				</div>
				<p class="text-xs text-muted">{t('shop.set.public_help')}</p>
				<label class="flex cursor-pointer items-start gap-3 rounded-lg border border-line p-3">
					<input type="checkbox" class="checkbox mt-0.5" bind:checked={publicOpen} />
					<span class="grid gap-0.5">
						<span class="text-sm font-semibold text-ink">{t('shop.set.public_open_label')}</span>
						<span class="text-xs text-muted">{t('shop.set.public_open_help')}</span>
					</span>
				</label>
				{#if !publicOpen || errs.public_closed_message}
					<div class="form-control w-full">
						<label class="label" for="{formId}-pclosed"><span class="label-text">{t('shop.set.public_closed_message')}</span></label>
						<textarea id="{formId}-pclosed" class="textarea textarea-bordered min-h-20 w-full" maxlength="2000" bind:value={publicClosed} aria-describedby="{formId}-pclosed-help"></textarea>
						<span id="{formId}-pclosed-help" class="label-text-alt mt-1 block {errs.public_closed_message ? 'text-error' : ''}">{errs.public_closed_message || t('shop.set.public_closed_message_help')}</span>
					</div>
				{/if}
				{#if publicOpen}
					<div class="grid gap-1">
						<label class="label" for="{formId}-plink"><span class="label-text">{t('shop.set.public_link')}</span></label>
						<div class="flex items-center gap-2">
							<input id="{formId}-plink" class="input input-bordered input-sm min-w-0 flex-1 font-mono text-xs" readonly value={storeUrl} onfocus={(e) => e.currentTarget.select()} />
							<button class="btn btn-outline btn-sm gap-1" type="button" onclick={copyLink}>{#if copied}<Check size={14} /> {t('shop.set.copied')}{:else}<Copy size={14} /> {t('shop.set.copy')}{/if}</button>
						</div>
					</div>
				{/if}
			</section>
			<section class="card card-body card-hl content-start gap-3 {publicOpen || websiteError ? '' : 'lg:col-span-2'}">
				<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><CreditCard size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.card.payments')}</h2>
				<p class="text-xs text-muted">{t('shop.set.payments_help')}</p>
				<div class="grid gap-3">
					<div class="form-control w-full">
						<label class="label" for="{formId}-prov"><span class="label-text">{t('shop.set.provider')}</span></label>
						<select id="{formId}-prov" class="select select-bordered w-full" bind:value={provider}>
							<option value="">{t('shop.set.provider_none')}</option>
							{#each s.providers as p (p.key)}<option value={p.key}>{p.label}</option>{/each}
						</select>
						{#if errs.payment_provider}<span class="mt-1 block text-xs text-error">{errs.payment_provider}</span>{/if}
						{#if info}<span class="label-text-alt mt-1 block">{info.supports_refunds ? t('shop.set.refunds_yes') : t('shop.set.refunds_no')}</span>{/if}
					</div>
					<div><span class="badge {s.credentials_configured ? 'badge-success' : 'badge-warning'} gap-1"><KeyRound size={12} aria-hidden="true" /> {s.credentials_configured ? t('shop.set.configured') : t('shop.set.not_configured')}</span></div>
				</div>
				{#if info && info.credential_fields.length}
					<h3 class="mt-2 font-display text-xs font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><KeyRound size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.credentials')}</h3>
					<div class="grid gap-3">
						{#each info.credential_fields as f (f)}
							<Field label={f} type="password" autocomplete="new-password" bind:value={() => creds[f] ?? '', (v) => (creds[f] = v)} placeholder={s.credentials_configured && provider === s.payment_provider ? t('shop.set.keep') : ''} disabled={clear} error={errs[`credentials.${f}`] ?? errs.credentials} />
						{/each}
					</div>
					<p class="text-xs text-muted">{t('shop.set.credentials_help')}</p>
					{#if s.credentials_configured}
						<label class="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" class="checkbox checkbox-sm" bind:checked={clear} /> {t('shop.set.clear')}</label>
					{/if}
				{/if}
			</section>
			{#if publicOpen || websiteError}
				<section class="card card-body card-hl content-start gap-3">
					<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><Code size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.card.website')}</h2>
					<p class="text-xs text-muted">{t('shop.set.website_help')}</p>
					<div class="form-control w-full">
						<label class="label" for="{formId}-origins"><span class="label-text">{t('shop.set.embed_origins')}</span></label>
						<textarea id="{formId}-origins" class="textarea textarea-bordered min-h-20 w-full font-mono text-xs" placeholder="https://www.example.com" spellcheck="false" autocapitalize="off" bind:value={embedOrigins} aria-describedby="{formId}-origins-help"></textarea>
						<span id="{formId}-origins-help" class="label-text-alt mt-1 block {errs.embed_origins ? 'text-error' : ''}">{errs.embed_origins || t('shop.set.embed_origins_help')}</span>
					</div>
					<div class="form-control w-full">
						<label class="label" for="{formId}-expiry"><span class="label-text">{t('shop.set.unpaid_expiry')}</span></label>
						<input id="{formId}-expiry" class="input input-bordered w-32" type="text" inputmode="numeric" bind:value={expiryDays} aria-describedby="{formId}-expiry-help" />
						<span id="{formId}-expiry-help" class="label-text-alt mt-1 block {errs.public_unpaid_expiry_days ? 'text-error' : ''}">{errs.public_unpaid_expiry_days || t('shop.set.unpaid_expiry_help')}</span>
					</div>
					<div class="form-control w-full">
						<label class="label" for="{formId}-terms"><span class="label-text">{t('shop.set.terms_url')}</span></label>
						<input id="{formId}-terms" class="input input-bordered w-full" type="url" maxlength="200" bind:value={termsUrl} aria-describedby="{formId}-terms-help" />
						<span id="{formId}-terms-help" class="label-text-alt mt-1 block {errs.public_terms_url ? 'text-error' : ''}">{errs.public_terms_url || t('shop.set.terms_url_help')}</span>
					</div>
				</section>
			{/if}
			<section class="card card-body card-hl content-start gap-3">
				<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><PackageCheck size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.card.pickup')}</h2>
				<div class="form-control w-full">
					<label class="label" for="{formId}-pickup"><span class="label-text">{t('shop.set.pickup_label')}</span></label>
					<textarea id="{formId}-pickup" class="textarea textarea-bordered min-h-24 w-full" maxlength="2000" bind:value={pickupText} aria-describedby="{formId}-pickup-help"></textarea>
					<span id="{formId}-pickup-help" class="label-text-alt mt-1 block {errs.pickup_instructions ? 'text-error' : ''}">{errs.pickup_instructions || t('shop.set.pickup_help')}</span>
				</div>
				<div class="grid gap-1 rounded-lg border border-line p-3">
					<h3 class="font-display text-xs font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><FileText size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.card.payment_text')}</h3>
					{#if s.club_payment_instructions}<p class="text-sm whitespace-pre-line">{s.club_payment_instructions}</p>{:else}<p class="text-sm text-muted">{t('shop.set.payment_text_empty')}</p>{/if}
					<p class="text-xs text-muted">{t('shop.set.payment_text_help')}{#if data.me.can_manage_settings}<a class="link ml-1" href="/settings">{t('shop.set.payment_text_link')}</a>{/if}</p>
				</div>
			</section>
			<section class="card card-body card-hl content-start gap-3">
				<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><ReceiptText size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.card.invoices')}</h2>
				<div class="grid gap-3">
					<Field label={t('shop.set.due_days')} type="number" min="0" max="365" bind:value={dueDays} error={errs.invoice_due_days} help={t('shop.set.due_days_help')} />
					<div class="form-control w-full">
						<label class="label" for="set-vat"><span class="label-text">{t('shop.set.vat')}</span></label>
						<select id="set-vat" class="select select-bordered w-full {errs.vat_mode ? 'select-error' : ''}" bind:value={vatMode} disabled={!s.can_edit_vat}>
							<option value="off">{t('shop.set.vat_off')}</option>
							<option value="included">{t('shop.set.vat_included')}</option>
						</select>
						{#if errs.vat_mode}<span class="mt-1 block text-xs text-error">{errs.vat_mode}</span>{:else}<span class="label-text-alt mt-1 block">{s.can_edit_vat ? t('shop.set.vat_help') : t('shop.set.vat_locked')}</span>{/if}
					</div>
				</div>
			</section>
			<div class="min-w-0 lg:col-span-2">
				{#key discards}
					<ShopNumbering rows={s.numbering} placeholders={s.numbering_placeholders} errors={errs} canEditInvoice={s.can_edit_invoice_numbering} bind:changes={numberingChanges} />
				{/key}
			</div>
		</form>

		<aside class="grid content-start gap-5 xl:sticky xl:top-20">
			<section class="card card-body card-hl gap-3">
				<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><Settings2 size={16} class="shrink-0" aria-hidden="true" /> {t('shop.card.actions')}</h2>
				{#if dirty}<p class="text-xs font-semibold text-warn-text">{t('shop.unsaved')}</p>{/if}
				<button class="btn btn-primary gap-2" type="submit" form={formId} disabled={busy || !dirty}><Save size={16} /> {t('common.save')}</button>
				{#if dirty}<button class="btn btn-outline" type="button" onclick={discard} disabled={busy}>{t('shop.set.discard')}</button>{/if}
			</section>
			{#if info}
				<section class="card card-body card-hl gap-2">
					<h2 class="font-display text-sm font-extrabold tracking-[.08em] text-ink uppercase flex items-center gap-2"><Webhook size={16} class="shrink-0" aria-hidden="true" /> {t('shop.set.webhook')}</h2>
					<p class="text-xs text-muted">{t('shop.set.webhook_help')}</p>
					<input class="input input-bordered input-sm w-full font-mono text-xs" readonly value={webhook(info.key)} aria-label={t('shop.set.webhook')} onfocus={(e) => e.currentTarget.select()} />
				</section>
			{/if}
		</aside>
	</div>
</div>
