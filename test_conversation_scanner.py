import unittest

from conversation_scanner import (
    append_new_conversations,
    get_conversation_name,
)


class ConversationOrderTests(unittest.TestCase):
    def test_preserves_zalo_order_and_deduplicates_scrolled_rows(self):
        conversations = []
        seen = set()

        first_count = append_new_conversations(
            conversations,
            seen,
            ["Sáng Vũ", "Gia Yên", "Thảo Thảo"]
        )
        second_count = append_new_conversations(
            conversations,
            seen,
            ["Gia Yên", "Đức Thắng", "Sáng Vũ"]
        )

        self.assertEqual(
            conversations,
            ["Sáng Vũ", "Gia Yên", "Thảo Thảo", "Đức Thắng"]
        )
        self.assertEqual(first_count, 3)
        self.assertEqual(second_count, 1)

    def test_extracts_name_after_non_name_text(self):
        self.assertEqual(
            get_conversation_name(["🔥", " Mun "]),
            "Mun"
        )

    def test_ignores_only_invalid_or_decoration_text(self):
        self.assertIsNone(get_conversation_name(["...", "🔥", "🚀"]))

    def test_deduplicates_nfc_nfd_case_and_nbsp(self):
        conversations = []
        seen = set()

        added = append_new_conversations(
            conversations,
            seen,
            ["Pha\u0301t\xa0Sang Trọng", "phát sang trọng", "PHÁT  SANG TRỌNG"]
        )

        self.assertEqual(added, 1)
        self.assertEqual(conversations, ["Phát Sang Trọng"])


if __name__ == "__main__":
    unittest.main()
