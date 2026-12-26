import type { Me } from '#lib/types.ts';
import type { Payment } from '#lib/shop-orders.ts';

export { badPayload, dateTime, day, failed, money, parsePayload } from '#lib/shop.ts';

/** Charge invoices (Finance → Invoices): invoices staff write for amounts that are not shop items, such as a fine. Own permission, no shop needed. */
export const chargesOn = (me: Me) => !!me.can_manage_charges;

export type ChargeStatus = 'draft' | 'sent' | 'partially_paid' | 'overdue' | 'paid' | 'cancelled';
export const TABS = ['all', 'draft', 'open', 'overdue', 'paid', 'cancelled'] as const;
export type ChargeTab = (typeof TABS)[number];

export type ChargeItem = {
	id: string;
	status: ChargeStatus;
	/** The invoice number once sent; a draft has none yet. */
	number: string | null;
	/** `id` is null for someone outside the club. */
	member: { id: string | null; name: string };
	summary: string;
	total: string;
	amount_paid: string;
	amount_due: string;
	due_date: string | null;
	issued_at: string | null;
	created: string;
	reminders_sent: number;
	/** Issued but not sent yet: the member cannot see it. */
	held: boolean;
};
export type ChargeSummary = { drafts: number; open: number; overdue: number; paid: number; cancelled: number; open_amount: string; overdue_amount: string };
export type ChargeList = { count: number; results: ChargeItem[]; summary: ChargeSummary };
export type ChargeLine = { id: string; description: string; quantity: number; unit_price: string; line_total: string };
export type ChargeDetail = ChargeItem & {
	lines: ChargeLine[];
	notes: string;
	/** Printed on the invoice and repeated in the email. */
	invoice_text: string;
	/** This invoice's own payment instructions (empty: the club's standard ones, `default_payment_instructions`). */
	payment_instructions: string;
	default_payment_instructions: string;
	payments: Payment[];
	last_reminder_at: string | null;
	is_draft: boolean;
	can_cancel: boolean;
	can_remind: boolean;
	can_record_payment: boolean;
	recipient_email: string;
	/** The club manages its invoices externally and this one has a number: it can be changed. */
	number_editable: boolean;
	/** The club manages its invoices externally: "send" only issues the invoice, releasing it sends it. */
	invoices_external: boolean;
};
export type ChargeSettings = { reminders_enabled: boolean; after_days: number; repeat_days: number; max_reminders: number; invoice_due_days: number; default_payment_instructions?: string };

export type LineIn = { description: string; quantity: number; unit_price: string };
export type ChargeIn = { member_id?: string; payer?: { name: string; email: string }; lines: LineIn[]; due_date: string | null; notes: string; invoice_text: string; payment_instructions: string };

export const chargeHref = (id: string) => `/finance/charges/${id}`;
export const chargePdfHref = (id: string) => `/api/v1/finance/charges/${id}/pdf`;

export const statusBadge = (s: ChargeStatus): string => ({ draft: 'badge-neutral', sent: 'badge-info', partially_paid: 'badge-warning', overdue: 'badge-error', paid: 'badge-success', cancelled: 'badge-neutral' })[s] ?? 'badge-neutral';
