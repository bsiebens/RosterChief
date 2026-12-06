<script lang="ts">
	/** Release note text. `html` is rendered and sanitised by the server (Markdown -> nh3), never built in the browser. */
	let { html }: { html: string } = $props();
</script>

<!-- eslint-disable-next-line svelte/no-at-html-tags -->
<div class="release-body">{@html html}</div>
