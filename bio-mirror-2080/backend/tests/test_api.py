import unittest

from fastapi import HTTPException

from main import VerifyRequest, challenges, verify


class VerificationTests(unittest.TestCase):
    def setUp(self):
        challenges["test-challenge"] = {"secret": "2080"}

    def tearDown(self):
        challenges.pop("test-challenge", None)

    def test_valid_answer_uses_weighted_trust_score(self):
        result = verify(
            VerifyRequest(
                challenge_id="test-challenge",
                answer="2080",
                path_efficiency=0.8,
                reaction_time_ms=1000,
            )
        )
        self.assertEqual(result, {"score": 92, "status": "VERIFIED"})

    def test_trap_answer_is_blocked(self):
        result = verify(
            VerifyRequest(
                challenge_id="test-challenge",
                answer="BOT_VISION_TRAP",
            )
        )
        self.assertEqual(result, {"score": 0, "status": "AI_DETECTED"})

    def test_honeypot_trigger_blocks_correct_answer(self):
        result = verify(
            VerifyRequest(
                challenge_id="test-challenge",
                answer="2080",
                honeypot_triggered=True,
            )
        )
        self.assertEqual(result, {"score": 0, "status": "AI_DETECTED"})

    def test_unknown_challenge_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            verify(VerifyRequest(challenge_id="missing", answer="2080"))
        self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
