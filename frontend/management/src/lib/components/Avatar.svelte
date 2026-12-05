<script lang="ts">
	/** Round avatar: the photo when there is one, else initials on the club's secondary colour (old panel's `_avatar.html`). */
	let { first_name = '', last_name = '', photoUrl = null, size = 'h-8 w-8', text = 'text-xs', photoSize = 'md' }: { first_name?: string; last_name?: string; photoUrl?: string | null; size?: string; text?: string; photoSize?: 'sm' | 'md' | 'lg' } = $props();
	// Ask the server for a smaller copy of the picture (made on first use) instead of the full upload; a preview chosen on this device is left alone.
	const src = $derived(photoUrl && !/^(blob|data):/.test(photoUrl) ? `${photoUrl}${photoUrl.includes('?') ? '&' : '?'}size=${photoSize}` : photoUrl);
	const initials = $derived(((first_name[0] ?? '') + (last_name[0] ?? '')).toUpperCase() || '?');
</script>

<span class="inline-flex shrink-0 no-underline">
	{#if photoUrl}
		<img {src} alt="" loading="lazy" decoding="async" class="{size} rounded-full object-cover object-top" />
	{:else}
		<span class="{size} {text} flex items-center justify-center rounded-full bg-club font-display font-extrabold text-club-content">{initials}</span>
	{/if}
</span>
