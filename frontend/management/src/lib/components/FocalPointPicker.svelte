<script lang="ts">
	import { t } from '#lib/i18n.svelte.ts';

	/** Click (or drag, or use the arrow keys) on a picture to say where a cropped display of it should centre; percent from the left/top. */
	let { src, x = $bindable(50), y = $bindable(50) }: { src: string; x: number; y: number } = $props();

	const clamp = (n: number) => Math.max(0, Math.min(100, Math.round(n)));
	let dragging = false;
	function pick(e: PointerEvent) {
		// Measured on the picture itself, so letterboxing around a tall picture never shifts the point.
		const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
		x = clamp(((e.clientX - r.left) / r.width) * 100);
		y = clamp(((e.clientY - r.top) / r.height) * 100);
	}
	function onKey(e: KeyboardEvent) {
		const step = e.shiftKey ? 10 : 1;
		const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
		if (!d) return;
		e.preventDefault();
		x = clamp(x + d[0]);
		y = clamp(y + d[1]);
	}
</script>

<div class="flex justify-center">
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<div
		class="relative max-w-full cursor-crosshair touch-none overflow-hidden rounded-lg border border-line select-none focus-visible:ring-2 focus-visible:ring-club"
		role="slider"
		tabindex="0"
		aria-label={t('news.focal.point', { x, y })}
		aria-valuenow={x}
		aria-valuemin="0"
		aria-valuemax="100"
		onpointerdown={(e) => ((dragging = true), (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId), pick(e))}
		onpointermove={(e) => dragging && pick(e)}
		onpointerup={() => (dragging = false)}
		onkeydown={onKey}>
		<img class="block max-h-[60vh] max-w-full" {src} alt="" draggable="false" />
		<div class="pointer-events-none absolute size-6 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-club/80 shadow-md" style:left="{x}%" style:top="{y}%"></div>
	</div>
</div>
<div class="font-mono text-xs text-muted" aria-live="polite">{t('news.focal.point', { x, y })}</div>
