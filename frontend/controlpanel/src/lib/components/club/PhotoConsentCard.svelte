<script lang="ts">
	import { Camera } from '@lucide/svelte';
	import { platform } from '#lib/api.ts';
	import type { ClubDetail, PhotoConsent } from '#lib/clubs.ts';
	import Alert from '../Alert.svelte';
	import Modal from '../Modal.svelte';

	/** How many people of the club have consented to public photos, and (superusers) a one-off switch-on for everyone. */
	let { club, consent, isSuperuser, onchange }: { club: ClubDetail; consent: PhotoConsent; isSuperuser: boolean; onchange: () => void } = $props();

	let confirmOpen = $state(false);
	let error = $state('');
	let notice = $state('');
	let busy = $state(false);
	const pending = $derived(consent.to_enable);
	const REASONS = { withdrew: 'withdrew consent', registered_without: 'registered without giving it' } as const;
	const people = (n: number) => (n === 1 ? 'person' : 'people');

	function ask() {
		error = '';
		notice = '';
		confirmOpen = true;
	}

	async function enable() {
		busy = true;
		error = '';
		const r = await platform<PhotoConsent & { updated: number }>('POST', `/clubs/${club.id}/photo-consent`);
		busy = false;
		if (!r.ok) return (error = r.message ?? 'Photo consent could not be switched on.');
		confirmOpen = false;
		notice = `Photo consent switched on for ${r.data!.updated} ${people(r.data!.updated)}.`;
		onchange();
	}
</script>

<section class="card flex flex-col gap-3 p-4">
	<h2 class="flex items-center gap-2 font-display text-sm font-extrabold uppercase"><Camera size={16} aria-hidden="true" /> Photo consent</h2>
	{#if notice}<Alert kind="success">{notice}</Alert>{/if}
	<p class="text-sm text-muted">{consent.consented} of {consent.members} people may have their player and staff pictures shown publicly.</p>
	{#if consent.skipped_count}<p class="text-sm text-muted">{consent.skipped_count} {people(consent.skipped_count)} said no and will not be changed.</p>{/if}
	{#if isSuperuser}
		<button class="btn btn-outline self-start" type="button" disabled={pending === 0} onclick={ask}>Enable photo consent</button>
	{/if}
</section>

<Modal bind:open={confirmOpen} title="Enable photo consent?">
	<p class="text-sm">This gives consent for <strong>{pending}</strong> {people(pending)} of <strong>{club.name}</strong>, including children. Their player and staff pictures become visible on the public website and API.</p>
	{#if consent.skipped.length}
		<p class="mt-3 text-sm"><strong>{consent.skipped.length}</strong> {people(consent.skipped.length)} said no and {consent.skipped.length === 1 ? 'is' : 'are'} skipped:</p>
		<ul class="mt-1 max-h-48 divide-y divide-edge overflow-y-auto rounded border border-edge text-sm">
			{#each consent.skipped as person (person.id)}
				<li class="flex flex-wrap justify-between gap-x-3 px-3 py-1.5"><span class="font-semibold text-ink">{person.name}</span><span class="text-muted">{REASONS[person.reason]}</span></li>
			{/each}
		</ul>
		<p class="mt-1 text-xs text-muted">Someone who has agreed since can be ticked on their member page.</p>
	{/if}
	<p class="mt-2 text-sm">Refusals that were never recorded here (on paper, by email, or lost in an import) cannot be recognised. Only do this when the club has collected that consent. It runs once: people added later start without it. There is no bulk undo; consent can only be removed person by person.</p>
	{#if error}<div class="mt-3"><Alert kind="error">{error}</Alert></div>{/if}
	<div class="modal-action">
		<button class="btn btn-outline" type="button" onclick={() => (confirmOpen = false)}>Cancel</button>
		<button class="btn btn-primary" type="button" disabled={busy} onclick={enable}>Enable consent</button>
	</div>
</Modal>
