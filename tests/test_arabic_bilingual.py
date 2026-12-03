"""Tests for bilingual Arabic + English discovery, label merging, and Accept-Language negotiation."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import httpx

import server


class TestArabicBilingualSupport(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        server._ACCEPT_LANGUAGE_PROBED_ORIGINS.clear()
        server._OMIT_ACCEPT_LANGUAGE_ORIGINS.clear()

    def test_unicode_tokenizer_preserves_arabic_and_normalizes_variants(self) -> None:
        tokens = server._query_tokens("الناتج المحلّي الإجمالي")
        self.assertIn("الناتج", tokens)
        self.assertIn("المحلي", tokens)
        self.assertIn("الاجمالي", tokens)

    def test_match_score_finds_arabic_in_bilingual_merged_label(self) -> None:
        merged = server._merge_multilingual_labels(
            {
                "id": "DF_ES_GDP_CONST_ANNU",
                "names": {
                    "en": "Annually Gross Domestic Product (GDP) at Constant Prices",
                    "ar": "الناتج المحلي الإجمالي بالأسعار الثابتة السنوي",
                },
            }
        )
        self.assertIn("Gross Domestic Product", merged["name"])
        self.assertIn("الناتج المحلي", merged["name"])
        self.assertGreater(server._match_score(merged["name"], "الناتج المحلي"), 0)
        self.assertGreater(server._match_score(merged["name"], "gross domestic product"), 0)

    def test_matching_code_label_resolves_arabic_or_english_part(self) -> None:
        codes = [
            {
                "id": "ARE",
                "name": "United Arab Emirates / الإمارات العربية المتحدة",
            }
        ]
        self.assertEqual(server._matching_code_label(codes, "الإمارات العربية المتحدة")[0], "ARE")
        self.assertEqual(server._matching_code_label(codes, "الامارات")[0], "ARE")
        self.assertEqual(server._matching_code_label(codes, "United Arab Emirates")[0], "ARE")

    async def test_get_json_sends_en_ar_for_stat_suite_without_star(self) -> None:
        seen_headers: list[dict[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_headers.append(dict(request.headers))
            return httpx.Response(
                200,
                json={
                    "data": {
                        "dataflows": [
                            {
                                "id": "DF_SDG_2_1_1",
                                "names": {"en": "Undernourishment", "ar": "نقص التغذية"},
                            }
                        ]
                    }
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch.object(server, "_client", return_value=client):
                payload = await server._get_json("https://nsi.example/rest/dataflow/all/all/latest")

        self.assertEqual(len(seen_headers), 1)
        self.assertEqual(seen_headers[0].get("accept-language"), "en,ar")
        self.assertEqual(
            payload["data"]["dataflows"][0]["name"],
            "Undernourishment / نقص التغذية",
        )

    async def test_get_json_adapts_to_fusion_by_omitting_accept_language(self) -> None:
        seen_langs: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            lang = request.headers.get("accept-language")
            seen_langs.append(lang)
            if lang:
                # Fusion filters to only the first locale when Accept-Language is sent
                names = {"en": "GDP"}
            else:
                names = {"en": "GDP", "ar": "الناتج المحلي"}
            return httpx.Response(200, json={"data": {"dataflows": [{"id": "DF_GDP", "names": names}]}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch.object(server, "_http_client", client):
                p1 = await server._get_json("https://fusion.example/rest/dataflow/all/all/latest")
                p2 = await server._get_json("https://fusion.example/rest/dataflow/all/all/latest")

        # First call probes en,ar -> omitted; second call immediately omits Accept-Language
        self.assertEqual(seen_langs, ["en,ar", None, None])
        self.assertEqual(p1["data"]["dataflows"][0]["name"], "GDP / الناتج المحلي")
        self.assertEqual(p2["data"]["dataflows"][0]["name"], "GDP / الناتج المحلي")


if __name__ == "__main__":
    unittest.main()
