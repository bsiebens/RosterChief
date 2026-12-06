<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { Pencil, Plus, Trash2 } from '@lucide/svelte';
	import { platform } from '#lib/api.ts';
	import Alert from '#lib/components/Alert.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import ReleaseNoteBody from '#lib/components/ReleaseNoteBody.svelte';
	import ReleaseNoteDialog from '#lib/components/ReleaseNoteDialog.svelte';
	import type { ReleaseNote } from '#lib/releaseNotes.ts';

	let { data } = $props();

	let editing = $state<ReleaseNote | null>(null);
	let editorOpen = $state(false);
	let deleting = $state<ReleaseNote | null>(null);
	let deleteOpen = $state(false);
	let notice = $state('');
	let failure = $state('');
	let busy = $state(false);

	const refresh = () => invalidate('app:release-notes');
	const when = (iso: string) => new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });

	function openEditor(note: ReleaseNote | null) {
		editing = note;
		editorOpen = true;
	}

	async function done(message: string) {
		notice = message;
		failure = '';
		await refresh();
	}

	async function toggle(note: ReleaseNote) {
		busy = true;
		const r = await platform('POST', `/release-notes/${note.id}/${note.published_at ? 'unpublish' : 'publish'}`);
		busy = false;
		if (!r.ok) return (failure = r.message ?? 'That did not work.');
		await done(note.published_at ? 'Release note taken back to draft.' : 'Release note published. Admins and staff see it at their next visit.');
	}

	async function remove() {
		if (!deleting) return;
		busy = true;
		const r = await platform('DELETE', `/release-notes/${deleting.id}`);
		busy = false;
		if (!r.ok) return (failure = r.message ?? 'The release note could not be deleted.');
		deleteOpen = false;
		await done('Release note deleted.');
	}
</script>

<svelte:head><title>Release notes · RosterChief</title></svelte:head>

<div class="flex flex-wrap items-start justify-between gap-3">
	<div>
		<h1 class="font-display text-2xl leading-none font-extrabold tracking-[.04em] text-ink uppercase">Release notes</h1>
		<p class="mt-1.5 font-mono text-[11px] text-muted">Shown once, in a pop-up, to every club admin and staff member at their next visit. Once they close it, it does not come back for them. Notes stop popping up 60 days after publishing.</p>
	</div>
	<button class="btn btn-primary btn-sm" onclick={() => openEditor(null)}><Plus size={14} aria-hidden="true" /> New release note</button>
</div>

{#if data.error}<Alert kind="error">{data.error}</Alert>{/if}
{#if failure}<Alert kind="error">{failure}</Alert>{/if}
{#if notice}<Alert kind="success">{notice}</Alert>{/if}

{#if data.notes.length === 0 && !data.error}
	<div class="card"><div class="card-body text-sm text-muted">No release notes yet.</div></div>
{/if}

{#each data.notes as note (note.id)}
	<div class="card">
		<div class="card-body gap-3">
			<div class="flex flex-wrap items-start justify-between gap-3">
				<div>
					<div class="flex flex-wrap items-center gap-2">
						<span class="badge badge-outline font-mono">v{note.version}</span>
						{#if note.published_at}<span class="badge badge-success">Published</span>{:else}<span class="badge">Draft</span>{/if}
					</div>
					<h2 class="mt-1 font-display text-lg font-extrabold text-ink uppercase">{note.title}</h2>
					<div class="mt-0.5 font-mono text-[11px] text-muted">
						{note.published_at ? `Published ${when(note.published_at)} · closed by ${note.seen_count}` : `Written ${when(note.created)}`}
					</div>
				</div>
				<div class="flex flex-wrap items-center gap-2">
					<button class="btn btn-outline btn-sm" disabled={busy} onclick={() => toggle(note)}>{note.published_at ? 'Unpublish' : 'Publish'}</button>
					<button class="btn btn-outline btn-sm" onclick={() => openEditor(note)}><Pencil size={13} aria-hidden="true" /> Edit</button>
					<button
						class="btn btn-outline btn-error btn-sm"
						onclick={() => {
							deleting = note;
							deleteOpen = true;
						}}><Trash2 size={13} aria-hidden="true" /> Delete</button
					>
				</div>
			</div>
			<details>
				<summary class="cursor-pointer text-sm text-muted">Show the text</summary>
				<div class="mt-3"><ReleaseNoteBody html={note.body_html} /></div>
			</details>
		</div>
	</div>
{/each}

<ReleaseNoteDialog bind:open={editorOpen} note={editing} defaultVersion={data.platformVersion} ondone={done} />

<Modal bind:open={deleteOpen} title="Delete release note">
	{#if deleting}
		<p class="text-sm">Delete “{deleting.title}” (v{deleting.version})? {deleting.published_at ? 'It disappears for everyone who has not closed it yet.' : ''}</p>
		<div class="mt-4 flex justify-end gap-2">
			<button class="btn btn-ghost" onclick={() => (deleteOpen = false)}>Cancel</button>
			<button class="btn btn-error" disabled={busy} onclick={remove}>Delete</button>
		</div>
	{/if}
</Modal>
