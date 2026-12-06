<script lang="ts">
	import { platform } from '#lib/api.ts';
	import type { ReleaseNote } from '#lib/releaseNotes.ts';
	import Alert from './Alert.svelte';
	import Field from './Field.svelte';
	import Modal from './Modal.svelte';
	import ReleaseNoteBody from './ReleaseNoteBody.svelte';

	let {
		open = $bindable(false),
		note,
		defaultVersion,
		ondone
	}: { open: boolean; note: ReleaseNote | null; defaultVersion: string; ondone: (message: string) => void } = $props();

	let version = $state('');
	let title = $state('');
	let body = $state('');
	let error = $state('');
	let fields = $state<Record<string, string>>({});
	let busy = $state(false);
	let previewHtml = $state('');

	// Reset the form each time the dialog opens.
	let wasOpen = false;
	$effect(() => {
		if (open && !wasOpen) {
			version = note?.version ?? defaultVersion;
			title = note?.title ?? '';
			body = note?.body ?? '';
			previewHtml = note?.body_html ?? '';
			error = '';
			fields = {};
			busy = false;
		}
		wasOpen = open;
	});

	// Live preview from the server's own renderer, so what is shown here is exactly what admins will see.
	let timer: ReturnType<typeof setTimeout>;
	$effect(() => {
		const text = body;
		if (!open) return;
		clearTimeout(timer);
		timer = setTimeout(async () => {
			const r = await platform<{ html: string }>('POST', '/release-notes/preview', { body: text });
			if (r.ok) previewHtml = r.data?.html ?? '';
		}, 300);
		return () => clearTimeout(timer);
	});

	const published = $derived(!!note?.published_at);

	async function save(publish: boolean) {
		busy = true;
		error = '';
		fields = {};
		const payload = { version: version.trim(), title: title.trim(), body, publish };
		const r = note ? await platform<ReleaseNote>('PUT', `/release-notes/${note.id}`, payload) : await platform<ReleaseNote>('POST', '/release-notes', payload);
		busy = false;
		if (!r.ok) {
			fields = r.fields;
			error = r.message ?? 'The release note could not be saved.';
			return;
		}
		open = false;
		ondone(publish ? 'Release note published. Admins and staff see it at their next visit.' : 'Release note saved.');
	}
</script>

<Modal bind:open title={note ? 'Edit release note' : 'New release note'} wide>
	<form
		class="flex flex-col gap-4"
		onsubmit={(e) => {
			e.preventDefault();
			save(false);
		}}
	>
		{#if error}<Alert kind="error">{error}</Alert>{/if}
		{#if published}<Alert kind="info">This note is published. Changes show up for people who have not closed it yet, and it does not pop up again for those who have.</Alert>{/if}
		<div class="grid gap-4 sm:grid-cols-[10rem_1fr]">
			<Field label="Version" bind:value={version} error={fields.version} maxlength={40} required />
			<Field label="Title" bind:value={title} error={fields.title} maxlength={200} required />
		</div>
		<div class="grid gap-4 lg:grid-cols-2">
			<div class="form-control">
				<label class="label" for="rn-body"><span class="label-text">Text (Markdown)</span></label>
				<textarea id="rn-body" class="textarea textarea-bordered h-80 w-full font-mono text-sm" bind:value={body} required aria-invalid={fields.body ? 'true' : undefined}></textarea>
				{#if fields.body}<span class="mt-1 block text-xs text-club-dark">{fields.body}</span>{:else}<span class="label-text-alt mt-1 block">**bold**, *italic*, # headings, - lists, [links](https://…), tables.</span>{/if}
			</div>
			<div class="form-control">
				<span class="label"><span class="label-text">Preview</span></span>
				<div class="h-80 overflow-y-auto rounded-md border border-line bg-white p-4"><ReleaseNoteBody html={previewHtml} /></div>
			</div>
		</div>
		<div class="flex flex-wrap justify-end gap-2">
			<button type="button" class="btn btn-ghost" onclick={() => (open = false)}>Cancel</button>
			{#if published}
				<button class="btn btn-primary" type="submit" disabled={busy}>Save changes</button>
			{:else}
				<button class="btn btn-outline" type="submit" disabled={busy}>Save as draft</button>
				<button class="btn btn-primary" type="button" disabled={busy} onclick={() => save(true)}>Publish now</button>
			{/if}
		</div>
	</form>
</Modal>
