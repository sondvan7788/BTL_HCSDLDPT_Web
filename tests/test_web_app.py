# -*- coding: utf-8 -*-
"""
Kiểm thử tích hợp cho Web App tìm kiếm giọng nói phụ nữ
sau khi cập nhật đặc trưng từ TrichXuat_3.py và dữ liệu features5.xlsx.
"""
import io
import sys
import unittest
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parent.parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import app as web_app


class TestVoiceRetrievalWebApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = web_app.app.test_client()
        cls.sample_wav = web_app.AUDIO_DIR / "common_voice_en_10208830.wav"

    def test_stats_endpoint_has_1000_files(self):
        resp = self.client.get("/api/stats")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["data"]["num_files"], 1000)

    def test_database_list_and_charts(self):
        resp_list = self.client.get("/api/database/list?page=1&limit=5")
        self.assertEqual(resp_list.status_code, 200)
        data_list = resp_list.get_json()
        self.assertTrue(data_list["success"])
        self.assertEqual(data_list["total"], 1000)
        self.assertEqual(len(data_list["items"]), 5)

        resp_chart = self.client.get("/api/database/chart_data")
        self.assertEqual(resp_chart.status_code, 200)
        data_chart = resp_chart.get_json()
        self.assertTrue(data_chart["success"])
        self.assertEqual(sum(data_chart["f0_distribution"]["counts"]), 1000)

    def test_search_matches_features5_database(self):
        self.assertTrue(self.sample_wav.exists(), f"Missing sample file: {self.sample_wav}")
        with open(self.sample_wav, "rb") as f:
            audio_bytes = f.read()

        resp = self.client.post(
            "/api/search",
            data={"file": (io.BytesIO(audio_bytes), self.sample_wav.name), "top_k": "5"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["success"])

        results = payload["data"]["top_results"]
        self.assertEqual(len(results), 5)
        self.assertEqual(results[0]["file_name"], "common_voice_en_10208830.wav")
        self.assertGreater(results[0]["cosine_similarity"], 0.99)
        self.assertLess(results[0]["euclidean_distance_29d"], 0.1)

        # Kiểm tra F0 khớp với features5.xlsx (~213.0 Hz thay vì 215.98 Hz cũ)
        self.assertAlmostEqual(results[0]["pitch_f0_mean"], 213.0, delta=0.5)

        # Dọn file tạm vừa upload trong test
        audio_url = payload["data"]["query_info"].get("audio_url", "")
        if audio_url.startswith("/api/audio/upload/"):
            uploaded = web_app.UPLOAD_DIR / audio_url.rsplit("/", 1)[-1]
            if uploaded.exists():
                uploaded.unlink()

    def test_preprocess_audio_rms_normalization(self):
        from services.feature_extractor import TARGET_RMS, preprocess_audio
        import numpy as np

        y = preprocess_audio(self.sample_wav)
        self.assertIsNotNone(y)
        rms = float(np.sqrt(np.mean(y ** 2)))
        self.assertAlmostEqual(rms, TARGET_RMS, places=4)


if __name__ == "__main__":
    unittest.main()
