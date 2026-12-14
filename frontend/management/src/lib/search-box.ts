/**
 * A search box whose text also lives in the URL. Results load while the person keeps typing, so the URL lags behind the box:
 * it may only overwrite the box when it changed to something the box did not ask for (Clear, the back button, a link).
 */
export function searchBox(initial: string, search: (q: string) => void, wait = 400) {
	let seen = initial;
	let sent = initial;
	let timer: ReturnType<typeof setTimeout> | undefined;
	return {
		/** On every keystroke: searches once the typing pauses. */
		type(text: string) {
			clearTimeout(timer);
			timer = setTimeout(() => {
				const q = text.trim();
				if (q === sent) return;
				sent = q;
				search(q);
			}, wait);
		},
		/** Each time the URL's search is read: the text the box has to take over, or `null` to leave the box alone. */
		external(url: string): string | null {
			if (url === seen) return null;
			seen = url;
			if (url === sent) return null; // our own search coming back
			sent = url;
			clearTimeout(timer);
			return url;
		}
	};
}
