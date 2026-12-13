from types import SimpleNamespace

from django.test import SimpleTestCase

from club.wording import relabel

SLIPS = SimpleNamespace(official_invoices=False)
INVOICES = SimpleNamespace(official_invoices=True)


class RelabelTests(SimpleTestCase):
    def test_a_club_with_official_invoices_keeps_its_words(self):
        self.assertEqual(relabel("Send the invoice first.", "en", INVOICES), "Send the invoice first.")

    def test_payment_slips_in_every_language(self):
        self.assertEqual(relabel("An invoice and two invoices", "en", SLIPS), "A payment slip and two payment slips")
        self.assertEqual(relabel("Factuur voor deze facturen", "nl", SLIPS), "Betaalnota voor deze betaalnota’s")
        self.assertEqual(relabel("La facture est jointe.", "fr", SLIPS), "La note de paiement est jointe.")

    def test_placeholders_are_names_not_words(self):
        self.assertEqual(relabel("Invoice {invoice_number} for {invoice}", "en", SLIPS), "Payment slip {invoice_number} for {invoice}")
