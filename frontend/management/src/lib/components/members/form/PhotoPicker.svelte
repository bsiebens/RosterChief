<script lang="ts">
	import Avatar from '#lib/components/Avatar.svelte';
	import { t } from '#lib/i18n.svelte.ts';

	/** One picture slot of the member form: current picture, file input with a live preview, and a remove checkbox. */
	let {
		name,
		label,
		help,
		url = null,
		first_name = '',
		last_name = '',
		error
	}: { name: string; label: string; help: string; url?: string | null; first_name?: string; last_name?: string; error?: string } = $props();

	let preview = $state<string | null>(null);
	let remove = $state(false);
	const id = $props.id();

	function onPick(e: Event & { currentTarget: HTMLInputElement }) {
		if (preview) URL.revokeObjectURL(preview);
		const file = e.currentTarget.files?.[0];
		preview = file ? URL.createObjectURL(file) : null;
		if (file) remove = false;
	}
</script>

<!-- A column, so the picture slots fit side by side. -->
<div class="flex min-w-0 flex-col items-center gap-3 rounded-lg border border-line p-4">
	<span class="text-sm font-semibold text-ink" aria-hidden="true">{label}</span>
	<Avatar {first_name} {last_name} photoUrl={preview ?? (remove ? null : url)} size="h-28 w-28" text="text-3xl" />
	<div class="w-full min-w-0">
		<label class="sr-only" for={id}>{label}</label>
		<input {id} type="file" {name} accept="image/jpeg,image/png,image/webp" class="file-input file-input-bordered w-full {error ? 'input-error' : ''}" onchange={onPick} />
		{#if error}<span class="mt-1 block text-xs text-error">{error}</span>{:else}<span class="label-text-alt mt-1 block">{help}</span>{/if}
		{#if url && !preview}
			<label class="label mt-1 cursor-pointer justify-start gap-2">
				<input type="checkbox" name="remove_{name}" class="checkbox checkbox-sm" bind:checked={remove} />
				<span class="label-text">{t('members.form.photo_remove')}</span>
			</label>
		{/if}
	</div>
</div>
