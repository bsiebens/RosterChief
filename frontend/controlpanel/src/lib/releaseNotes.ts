export type ReleaseNote = {
	id: string;
	version: string;
	title: string;
	body: string;
	body_html: string;
	published_at: string | null;
	created: string;
	/** How many people closed the pop-up. */
	seen_count: number;
};
