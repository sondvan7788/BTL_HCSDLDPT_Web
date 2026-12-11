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
        self.assertGreaterEqual(payload["data"]["num_files"], 1000)

    def test_database_list_and_charts(self):
        resp_list = self.client.get("/api/database/list?page=1&limit=5")
        self.assertEqual(resp_list.status_code, 200)
        data_list = resp_list.get_json()
        self.assertTrue(data_list["success"])
        self.assertGreaterEqual(data_list["total"], 1000)
        self.assertEqual(len(data_list["items"]), 5)

        resp_chart = self.client.get("/api/database/chart_data")
        self.assertEqual(resp_chart.status_code, 200)
        data_chart = resp_chart.get_json()
        self.assertTrue(data_chart["success"])
        self.assertGreaterEqual(sum(data_chart["f0_distribution"]["counts"]), 1000)

        resp_recent = self.client.get("/api/database/recent?limit=5")
        self.assertEqual(resp_recent.status_code, 200)
        recent_payload = resp_recent.get_json()
        self.assertTrue(recent_payload["success"])
        self.assertEqual(len(recent_payload["items"]), 5)
        self.assertGreaterEqual(recent_payload["items"][0]["file_id"], recent_payload["items"][1]["file_id"])

    def test_database_range_filters(self):
        resp = self.client.get(
            "/api/database/list?page=1&limit=20"
            "&duration_min=5.2&duration_max=6.5"
            "&f0_min=200&f0_max=220"
            "&voiced_min=50&voiced_max=70"
            "&centroid_min=1300&centroid_max=2100"
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["success"])
        self.assertGreater(payload["total"], 0)
        for item in payload["items"]:
            self.assertGreaterEqual(item["duration_s"], 5.2)
            self.assertLessEqual(item["duration_s"], 6.5)
            self.assertGreaterEqual(item["pitch_f0_mean"], 200.0)
            self.assertLessEqual(item["pitch_f0_mean"], 220.0)
            self.assertGreaterEqual(item["voiced_pct"], 50.0)
            self.assertLessEqual(item["voiced_pct"], 70.0)
            self.assertGreaterEqual(item["spectral_centroid_mean"], 1300.0)
            self.assertLessEqual(item["spectral_centroid_mean"], 2100.0)

        resp_bad = self.client.get("/api/database/list?f0_min=abc")
        self.assertEqual(resp_bad.status_code, 400)

    def test_update_and_delete_audio_record(self):
        orig_name = "test_crud_orig.wav"
        renamed_name = "test_crud_renamed.wav"
        orig_path = web_app.AUDIO_DIR / orig_name
        renamed_path = web_app.AUDIO_DIR / renamed_name

        # Dọn trước nếu còn sót
        for name, p in ((orig_name, orig_path), (renamed_name, renamed_path)):
            with web_app.db_manager.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM audio_files WHERE file_name = %s;", (name,))
                conn.commit()
            if p.exists():
                p.unlink()

        try:
            with open(self.sample_wav, "rb") as f:
                audio_bytes = f.read()

            # 1. Thêm bản ghi tạm qua prepare_add + confirm_add
            prep = self.client.post(
                "/api/database/prepare_add",
                data={"file": (io.BytesIO(audio_bytes), self.sample_wav.name), "file_name": orig_name},
                content_type="multipart/form-data",
            ).get_json()["data"]
            conf_resp = self.client.post(
                "/api/database/confirm_add",
                json={"staging_id": prep["staging_id"], "file_name": orig_name},
            )
            self.assertEqual(conf_resp.status_code, 201)
            file_id = conf_resp.get_json()["data"]["file_id"]

            # 2. Đổi tên (rename only)
            upd_resp = self.client.put(
                f"/api/database/update/{file_id}",
                json={"file_name": renamed_name},
            )
            self.assertEqual(upd_resp.status_code, 200)
            self.assertFalse(orig_path.exists())
            self.assertTrue(renamed_path.exists())
            self.assertTrue(web_app.db_manager.file_exists(renamed_name))

            # 3. Thay thế file âm thanh mới (multipart)
            upd_file_resp = self.client.put(
                f"/api/database/update/{file_id}",
                data={"file": (io.BytesIO(audio_bytes), self.sample_wav.name), "file_name": renamed_name},
                content_type="multipart/form-data",
            )
            self.assertEqual(upd_file_resp.status_code, 200)
            self.assertTrue(renamed_path.exists())

            # 4. Xóa bản ghi
            del_resp = self.client.delete(f"/api/database/delete/{file_id}")
            self.assertEqual(del_resp.status_code, 200)
            self.assertFalse(renamed_path.exists())
            self.assertFalse(web_app.db_manager.file_exists(renamed_name))
        finally:
            for name, p in ((orig_name, orig_path), (renamed_name, renamed_path)):
                with web_app.db_manager.get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM audio_files WHERE file_name = %s;", (name,))
                    conn.commit()
                if p.exists():
                    p.unlink()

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
        self.assertEqual(len(payload["data"]["query_info"]["emb_192d"]), 192)
        self.assertEqual(results[0]["file_name"], "common_voice_en_10208830.wav")
        self.assertGreater(results[0]["cosine_similarity"], 0.99)
        self.assertLess(results[0]["euclidean_distance_29d"], 0.1)

        # Kiểm tra endpoint xem chi tiết 29D + 192D cho bản ghi trong CSDL
        resp_detail = self.client.get(f"/api/database/detail/{results[0]['file_id']}")
        self.assertEqual(resp_detail.status_code, 200)
        detail = resp_detail.get_json()["data"]
        self.assertEqual(len(detail["raw_29d"]), 29)
        self.assertEqual(len(detail["z_29d"]), 29)
        self.assertEqual(len(detail["emb_192d"]), 192)

        # Kiểm tra tìm kiếm hybrid chỉ truyền 1 đầu f0_min (tránh regression KeyError file_path / ignored filter)
        resp_f0 = self.client.post(
            "/api/search",
            data={"file": (io.BytesIO(audio_bytes), self.sample_wav.name), "top_k": "3", "f0_min": "200"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_f0.status_code, 200)
        f0_payload = resp_f0.get_json()
        self.assertTrue(f0_payload["success"])
        for item in f0_payload["data"]["top_results"]:
            self.assertGreaterEqual(item["pitch_f0_mean"], 200.0)
        f0_audio_url = f0_payload["data"]["query_info"].get("audio_url", "")
        if f0_audio_url.startswith("/api/audio/upload/"):
            uploaded_f0 = web_app.UPLOAD_DIR / f0_audio_url.rsplit("/", 1)[-1]
            if uploaded_f0.exists():
                uploaded_f0.unlink()

        # Kiểm tra tìm kiếm theo chế độ Âm học 29D (Euclid Z-Score)
        resp_29d = self.client.post(
            "/api/search",
            data={
                "file": (io.BytesIO(audio_bytes), self.sample_wav.name),
                "top_k": "5",
                "search_mode": "acoustic_29d",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_29d.status_code, 200)
        payload_29d = resp_29d.get_json()
        self.assertTrue(payload_29d["success"])
        self.assertEqual(payload_29d["data"]["search_mode"], "acoustic_29d")
        res_29d = payload_29d["data"]["top_results"]
        self.assertEqual(len(res_29d), 5)
        self.assertEqual(res_29d[0]["file_name"], "common_voice_en_10208830.wav")
        self.assertLess(res_29d[0]["euclidean_distance_29d"], 0.1)
        dists = [r["euclidean_distance_29d"] for r in res_29d]
        self.assertEqual(dists, sorted(dists))
        url_29d = payload_29d["data"]["query_info"].get("audio_url", "")
        if url_29d.startswith("/api/audio/upload/"):
            up_29d = web_app.UPLOAD_DIR / url_29d.rsplit("/", 1)[-1]
            if up_29d.exists():
                up_29d.unlink()

        resp_bad_mode = self.client.post(
            "/api/search",
            data={"file": (io.BytesIO(audio_bytes), self.sample_wav.name), "search_mode": "invalid"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_bad_mode.status_code, 400)

        # Kiểm tra tìm kiếm kết hợp (Hybrid 70% ECAPA-192D + 30% Âm học 29D)
        resp_hybrid = self.client.post(
            "/api/search",
            data={
                "file": (io.BytesIO(audio_bytes), self.sample_wav.name),
                "top_k": "5",
                "search_mode": "hybrid",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_hybrid.status_code, 200)
        payload_hybrid = resp_hybrid.get_json()
        self.assertTrue(payload_hybrid["success"])
        self.assertEqual(payload_hybrid["data"]["search_mode"], "hybrid")
        res_hybrid = payload_hybrid["data"]["top_results"]
        self.assertEqual(len(res_hybrid), 5)
        self.assertEqual(res_hybrid[0]["file_name"], "common_voice_en_10208830.wav")
        self.assertGreater(res_hybrid[0]["cosine_29d"], 0.99)
        self.assertGreater(res_hybrid[0]["similarity_score_pct"], 99.0)
        scores_hybrid = [r["similarity_score_pct"] for r in res_hybrid]
        self.assertEqual(scores_hybrid, sorted(scores_hybrid, reverse=True))
        url_hyb = payload_hybrid["data"]["query_info"].get("audio_url", "")
        if url_hyb.startswith("/api/audio/upload/"):
            up_hyb = web_app.UPLOAD_DIR / url_hyb.rsplit("/", 1)[-1]
            if up_hyb.exists():
                up_hyb.unlink()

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

    def test_ingest_prepare_confirm_and_cancel_flow(self):
        test_filename = "test_ingest_tmp_voice.wav"
        dest_wav = web_app.AUDIO_DIR / test_filename

        # Đảm bảo sạch trước khi test
        with web_app.db_manager.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM audio_files WHERE file_name = %s;", (test_filename,))
            conn.commit()
        if dest_wav.exists():
            dest_wav.unlink()

        try:
            with open(self.sample_wav, "rb") as f:
                audio_bytes = f.read()

            # 1. Chuẩn hóa & trích xuất xem trước
            resp_prep = self.client.post(
                "/api/database/prepare_add",
                data={
                    "file": (io.BytesIO(audio_bytes), self.sample_wav.name),
                    "file_name": test_filename,
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(resp_prep.status_code, 200)
            prep_payload = resp_prep.get_json()
            self.assertTrue(prep_payload["success"])
            prep_data = prep_payload["data"]
            staging_id = prep_data["staging_id"]
            self.assertEqual(prep_data["suggested_file_name"], test_filename)
            self.assertFalse(prep_data["already_exists"])
            self.assertEqual(len(prep_data["raw_29d"]), 29)
            self.assertEqual(len(prep_data["z_29d"]), 29)
            self.assertEqual(len(prep_data["emb_192d"]), 192)
            self.assertEqual(len(prep_data["emb_192d_preview"]), 10)

            # Kiểm tra stream file đã chuẩn hóa
            resp_stream = self.client.get(prep_data["preview_audio_url"])
            self.assertEqual(resp_stream.status_code, 200)
            resp_stream.close()

            # 2. Xác nhận lưu vào CSDL
            resp_conf = self.client.post(
                "/api/database/confirm_add",
                json={"staging_id": staging_id, "file_name": test_filename},
            )
            self.assertEqual(resp_conf.status_code, 201)
            conf_payload = resp_conf.get_json()
            self.assertTrue(conf_payload["success"])
            self.assertTrue(dest_wav.exists())
            self.assertTrue(web_app.db_manager.file_exists(test_filename))

            # 3. Kiểm tra trùng tên khi chuẩn hóa lại và hủy bỏ
            resp_prep2 = self.client.post(
                "/api/database/prepare_add",
                data={
                    "file": (io.BytesIO(audio_bytes), self.sample_wav.name),
                    "file_name": test_filename,
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(resp_prep2.status_code, 200)
            prep2_data = resp_prep2.get_json()["data"]
            self.assertTrue(prep2_data["already_exists"])

            resp_dup = self.client.post(
                "/api/database/confirm_add",
                json={"staging_id": prep2_data["staging_id"], "file_name": test_filename},
            )
            self.assertEqual(resp_dup.status_code, 409)

            resp_cancel = self.client.post(
                "/api/database/cancel_add",
                json={"staging_id": prep2_data["staging_id"]},
            )
            self.assertEqual(resp_cancel.status_code, 200)
        finally:
            with web_app.db_manager.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM audio_files WHERE file_name = %s;", (test_filename,))
                conn.commit()
            if dest_wav.exists():
                dest_wav.unlink()


if __name__ == "__main__":
    unittest.main()
