<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/management-api.ts';
	import { t } from '#lib/i18n.svelte.ts';
	import Modal from './Modal.svelte';

	/** Release notes from the platform team that this person has not closed yet. Opens once after sign-in, and never again for a note once closed. */
	type Note = { id: string; version: string; title: string; body_html: string; published_at: string };

	let notes = $state<Note[]>([]);
	let open = $state(false);
	let dismissed = false;

	onMount(async () => {
		const r = await api<Note[]>('GET', '/release-notes');
		if (r.ok && r.data?.length) {
			notes = r.data;
			open = true;
		}
	});

	/** Runs however the pop-up is closed (button, cross, Escape): the notes shown are marked as seen. */
	function dismiss() {
		if (dismissed || !notes.length) return;
		dismissed = true;
		void api('POST', '/release-notes/dismiss', { body: { ids: notes.map((n) => n.id) } });
	}
</script>

<Modal bind:open title={t('releasenotes.title')} wide closable onclose={dismiss}>
	<div class="flex max-h-[70vh] flex-col gap-6 overflow-y-auto pr-1">
		{#each notes as note (note.id)}
			<section>
				<div class="font-mono text-[11px] text-muted">{t('releasenotes.version', { version: note.version })}</div>
				<h3 class="mb-2 font-display text-xl font-extrabold text-ink uppercase">{note.title}</h3>
				<!-- Sanitised on the server (Markdown -> nh3): never built in the browser. -->
				<div class="release-body">{@html note.body_html}</div>
			</section>
		{/each}
	</div>
	<div class="mt-5 flex justify-end"><button class="btn btn-primary" type="button" onclick={() => (open = false)}>{t('releasenotes.close')}</button></div>
</Modal>
