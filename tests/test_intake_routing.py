"""Offline smoke checks for Role 2 intake classification.

These checks do not require LangGraph, Pinecone, or an API key.
"""
import unittest

from app.agents.intake import intake_agent


class IntakeRoutingTests(unittest.TestCase):
    def assertIntent(self, message, category, priority):
        result = intake_agent({"user_message": message})
        self.assertEqual(result["category"], category)
        self.assertEqual(result["priority"], priority)

    def test_knowledge_question(self):
        self.assertIntent("How do I connect to WiFi?", "kb_question", "P3")

    def test_floor_outage_gets_p1_system_check(self):
        self.assertIntent("WiFi is down for the whole 3rd floor", "system_check", "P1")

    def test_hardware_ticket(self):
        self.assertIntent("My laptop screen is cracked", "hardware", "P3")

    def test_disabled_account_beats_screen_keyword(self):
        self.assertIntent("My screen says my account is disabled", "password_reset", "P2")

    def test_lost_phone_mfa_routes_to_account_recovery(self):
        self.assertIntent("Lost my phone, can't get an MFA code", "password_reset", "P2")

    def test_password_reset_is_p2(self):
        self.assertIntent("Password expired, can't log in", "password_reset", "P2")

    def test_monitor_symptom_goes_to_knowledge_first(self):
        self.assertIntent("My monitor flickers and won't turn on", "kb_question", "P3")

    def test_security_incident(self):
        self.assertIntent("Someone signed in as me", "report_issue", "P1")

    def test_non_it_redirect(self):
        self.assertIntent("Who approves my PTO?", "non_it", "P3")


if __name__ == "__main__":
    unittest.main()
