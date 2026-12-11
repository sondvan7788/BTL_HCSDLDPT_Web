# -*- coding: utf-8 -*-
"""
postgres_db_manager.py
======================
Lớp Quản trị CSDL PostgreSQL (Data Access Object - DAO)
Cung cấp các API truy vấn, trích xuất dữ liệu và tìm kiếm tương đồng Top-K thuần SQL
trực tiếp trong PostgreSQL Database Engine.
"""
import os
import json
from pathlib import Path
import psycopg2
from psycopg2.extras import RealDictCursor
import numpy as np

class PostgresDatabaseManager:
    def __init__(self, host=None, port=None, user=None, password=None, dbname=None):
        # Đọc cấu hình từ config.json nếu có
        cfg = {}
        config_path = Path(__file__).resolve().parent.parent / "config.json"
        if config_path.exists():
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            except Exception:
                pass

        self.conn_params = {
            "host": host or cfg.get("pg_host") or os.environ.get("PGHOST", "localhost"),
            "port": int(port or cfg.get("pg_port") or os.environ.get("PGPORT", 5432)),
            "user": user or cfg.get("pg_user") or os.environ.get("PGUSER", "postgres"),
            "password": password or cfg.get("pg_password") or os.environ.get("PGPASSWORD", "123456"),
            "dbname": dbname or cfg.get("pg_database") or os.environ.get("PGDATABASE", "voice_multimedia_db")
        }

    def get_connection(self):
        """Khởi tạo kết nối tới PostgreSQL với con trỏ trả về Dictionary."""
        return psycopg2.connect(**self.conn_params, cursor_factory=RealDictCursor)

    def get_database_stats(self):
        """Thống kê tổng quan cơ sở dữ liệu trên PostgreSQL."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS total FROM audio_files;")
                num_files = cur.fetchone()["total"]

                cur.execute("SELECT AVG(duration_s) AS avg_d, MIN(duration_s) AS min_d, MAX(duration_s) AS max_d FROM audio_files;")
                d_row = cur.fetchone()

                cur.execute("SELECT AVG(pitch_f0_mean) AS avg_f, MIN(pitch_f0_mean) AS min_f, MAX(pitch_f0_mean) AS max_f FROM acoustic_features_29d;")
                f_row = cur.fetchone()

                cur.execute("SELECT pg_size_pretty(pg_database_size(current_database())) AS db_size;")
                db_size = cur.fetchone()["db_size"]

        return {
            "engine": "PostgreSQL 18",
            "database_name": self.conn_params["dbname"],
            "num_files": num_files,
            "duration": {
                "avg": round(d_row["avg_d"] or 0.0, 2),
                "min": round(d_row["min_d"] or 0.0, 2),
                "max": round(d_row["max_d"] or 0.0, 2),
            },
            "pitch_f0": {
                "avg": round(f_row["avg_f"] or 0.0, 2),
                "min": round(f_row["min_f"] or 0.0, 2),
                "max": round(f_row["max_f"] or 0.0, 2),
            },
            "database_size": db_size
        }

    def get_scaler_params(self):
        """Lấy bộ tham số mu và sigma để chuẩn hóa vector truy vấn mới."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT feature_name, mean_val, std_val FROM scaler_params;")
                rows = cur.fetchall()

        feature_names = [r["feature_name"] for r in rows]
        mu = np.array([r["mean_val"] for r in rows], dtype=np.float32)
        sigma = np.array([r["std_val"] for r in rows], dtype=np.float32)
        return feature_names, mu, sigma

    def search_top_k(self, query_emb, k=5):
        """
        Thực hiện tìm kiếm Top-K giọng nói tương đồng nhất THUẦN SQL trong PostgreSQL.
        Độ phức tạp được xử lý trực tiếp bởi Database Engine.
        """
        emb_list = [float(x) for x in query_emb]

        query_sql = """
        SELECT a.file_id, a.file_name, a.file_path, a.duration_s, a.voiced_pct,
               f.pitch_f0_mean, f.spectral_centroid_mean,
               cosine_similarity_192(e.embedding_array, %s) AS similarity
        FROM audio_files a
        JOIN acoustic_features_29d f ON a.file_id = f.file_id
        JOIN ecapa_features_192d e ON a.file_id = e.file_id
        ORDER BY similarity DESC
        LIMIT %s;
        """
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query_sql, (emb_list, k))
                results = cur.fetchall()

        return [dict(r) for r in results]

    def search_29d_euclid(self, query_z29, feature_names, query_emb=None, f0_min=None, f0_max=None, k=5):
        """
        Tìm kiếm Top-K theo khoảng cách Euclid trên 29 đặc trưng Z-Score trực tiếp trong PostgreSQL.
        """
        z_list = [float(x) for x in query_z29]
        if len(feature_names) != 29 or len(z_list) != 29:
            raise ValueError("Vector truy vấn 29D không hợp lệ.")

        dist_terms = " + ".join(f"POWER(z.z_{name} - %s, 2)" for name in feature_names)
        dist_expr = f"SQRT({dist_terms})"
        where_sql, f0_params = self._build_f0_where(f0_min=f0_min, f0_max=f0_max)

        if query_emb is not None:
            emb_list = [float(x) for x in query_emb]
            sim_select = "cosine_similarity_192(e.embedding_array, %s) AS similarity"
            params = z_list + [emb_list] + f0_params + [k]
        else:
            sim_select = "0.0 AS similarity"
            params = z_list + f0_params + [k]

        query_sql = f"""
        SELECT a.file_id, a.file_name, a.file_path, a.duration_s, a.voiced_pct,
               f.pitch_f0_mean, f.spectral_centroid_mean,
               {dist_expr} AS distance_29d,
               {sim_select}
        FROM audio_files a
        JOIN acoustic_features_29d f ON a.file_id = f.file_id
        JOIN acoustic_features_zscore_29d z ON a.file_id = z.file_id
        JOIN ecapa_features_192d e ON a.file_id = e.file_id
        {where_sql}
        ORDER BY distance_29d ASC
        LIMIT %s;
        """
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query_sql, tuple(params))
                results = cur.fetchall()

        return [dict(r) for r in results]

    @staticmethod
    def _build_f0_where(f0_min=None, f0_max=None):
        clauses = []
        params = []
        if f0_min is not None:
            clauses.append("f.pitch_f0_mean >= %s")
            params.append(f0_min)
        if f0_max is not None:
            clauses.append("f.pitch_f0_mean <= %s")
            params.append(f0_max)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return where_sql, params

    def search_hybrid(self, query_emb, f0_min=None, f0_max=None, k=5):
        """
        Truy vấn kết hợp (Hybrid Query): Lọc theo phạm vi đặc tính vật lý âm học (B-Tree Index)
        kết hợp xếp hạng tương đồng sinh trắc học sâu (Cosine Similarity).
        """
        emb_list = [float(x) for x in query_emb]
        where_sql, f0_params = self._build_f0_where(f0_min=f0_min, f0_max=f0_max)
        params = [emb_list] + f0_params + [k]

        query_sql = f"""
        SELECT a.file_id, a.file_name, a.file_path, a.duration_s, a.voiced_pct,
               f.pitch_f0_mean, f.spectral_centroid_mean,
               cosine_similarity_192(e.embedding_array, %s) AS similarity
        FROM audio_files a
        JOIN acoustic_features_29d f ON a.file_id = f.file_id
        JOIN ecapa_features_192d e ON a.file_id = e.file_id
        {where_sql}
        ORDER BY similarity DESC
        LIMIT %s;
        """
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query_sql, tuple(params))
                results = cur.fetchall()

        return [dict(r) for r in results]

    def search_29d_euclid(self, query_z29, feature_names, query_emb=None, f0_min=None, f0_max=None, k=5):
        """
        Tìm kiếm Top-K theo khoảng cách Euclid trên 29 đặc trưng Z-Score trực tiếp trong PostgreSQL.
        """
        z_list = [float(x) for x in query_z29]
        if len(feature_names) != 29 or len(z_list) != 29:
            raise ValueError("Vector truy vấn 29D không hợp lệ.")

        dist_terms = " + ".join(f"POWER(z.z_{name} - %s, 2)" for name in feature_names)
        dist_expr = f"SQRT({dist_terms})"
        where_sql, f0_params = self._build_f0_where(f0_min=f0_min, f0_max=f0_max)

        if query_emb is not None:
            emb_list = [float(x) for x in query_emb]
            sim_select = "cosine_similarity_192(e.embedding_array, %s) AS similarity"
            params = z_list + [emb_list] + f0_params + [k]
        else:
            sim_select = "0.0 AS similarity"
            params = z_list + f0_params + [k]

        query_sql = f"""
        SELECT a.file_id, a.file_name, a.file_path, a.duration_s, a.voiced_pct,
               f.pitch_f0_mean, f.spectral_centroid_mean,
               {dist_expr} AS distance_29d,
               {sim_select}
        FROM audio_files a
        JOIN acoustic_features_29d f ON a.file_id = f.file_id
        JOIN acoustic_features_zscore_29d z ON a.file_id = z.file_id
        JOIN ecapa_features_192d e ON a.file_id = e.file_id
        {where_sql}
        ORDER BY distance_29d ASC
        LIMIT %s;
        """
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query_sql, tuple(params))
                results = cur.fetchall()

        return [dict(r) for r in results]

    def search_combined(self, query_z29, feature_names, query_emb, alpha=0.7, f0_min=None, f0_max=None, k=5):
        """
        Tìm kiếm kết hợp trên vector hợp nhất 221D sau khi chuẩn hóa L2 cả 29D và 192D về cùng thang ||v||_2 = 1:
        v_221 = [sqrt(alpha) * (e / ||e||_2), sqrt(1 - alpha) * (z / ||z||_2)]
        => Cosine(v_q, v_x) = alpha * Cosine_192D + (1 - alpha) * Cosine_29D.
        """
        z_arr = np.asarray(query_z29, dtype=np.float64)
        emb_arr = np.asarray(query_emb, dtype=np.float64)
        if len(feature_names) != 29 or z_arr.shape != (29,) or emb_arr.shape != (192,):
            raise ValueError("Vector truy vấn 29D hoặc 192D không hợp lệ.")

        z_norm = float(np.linalg.norm(z_arr))
        z_unit = (z_arr / z_norm).tolist() if z_norm > 0 else [0.0] * 29
        emb_norm = float(np.linalg.norm(emb_arr))
        emb_unit = (emb_arr / emb_norm).tolist() if emb_norm > 0 else emb_arr.tolist()
        z_list = z_arr.tolist()

        dist_terms = " + ".join(f"POWER(z.z_{name} - %s, 2)" for name in feature_names)
        dist_expr = f"SQRT({dist_terms})"
        cand_z_norm_expr = "SQRT(" + " + ".join(f"POWER(z.z_{name}, 2)" for name in feature_names) + ")"
        dot_z_expr = " + ".join(f"(z.z_{name} * %s)" for name in feature_names)
        where_sql, f0_params = self._build_f0_where(f0_min=f0_min, f0_max=f0_max)

        alpha = float(alpha)
        beta = 1.0 - alpha
        cte_sql = f"""
        WITH scored AS (
            SELECT a.file_id, a.file_name, a.file_path, a.duration_s, a.voiced_pct,
                   f.pitch_f0_mean, f.spectral_centroid_mean,
                   {dist_expr} AS distance_29d,
                   CASE WHEN {cand_z_norm_expr} > 0
                        THEN ({dot_z_expr}) / {cand_z_norm_expr}
                        ELSE 0.0
                   END AS cosine_29d,
                   cosine_similarity_192(e.embedding_array, %s) AS similarity
            FROM audio_files a
            JOIN acoustic_features_29d f ON a.file_id = f.file_id
            JOIN acoustic_features_zscore_29d z ON a.file_id = z.file_id
            JOIN ecapa_features_192d e ON a.file_id = e.file_id
            {where_sql}
        )
        SELECT *,
               (%s * similarity + %s * cosine_29d) AS combined_score
        FROM scored
        ORDER BY combined_score DESC
        LIMIT %s;
        """
        cte_params = z_list + z_unit + [emb_unit] + f0_params + [alpha, beta, k]
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(cte_sql, tuple(cte_params))
                results = cur.fetchall()

        return [dict(r) for r in results]

    def get_audio_detail(self, file_name_or_id):
        """Lấy toàn bộ thông tin chi tiết một file âm thanh."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                if isinstance(file_name_or_id, int):
                    cond = "a.file_id = %s"
                else:
                    cond = "a.file_name = %s"

                query = f"""
                SELECT a.*, f.*, z.*, e.embedding_array, e.norm_l2
                FROM audio_files a
                JOIN acoustic_features_29d f ON a.file_id = f.file_id
                JOIN acoustic_features_zscore_29d z ON a.file_id = z.file_id
                JOIN ecapa_features_192d e ON a.file_id = e.file_id
                WHERE {cond};
                """
                cur.execute(query, (file_name_or_id,))
                row = cur.fetchone()
                return dict(row) if row else None

    def file_exists(self, file_name):
        """Kiểm tra file_name đã tồn tại trong bảng audio_files chưa."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM audio_files WHERE file_name = %s;", (file_name,))
                return cur.fetchone() is not None

    def insert_audio_record(self, file_name, file_path, metadata, raw_29d, z_29d, emb_192d, feature_names):
        """
        Thêm 1 bản ghi âm thanh mới cùng 29D raw, 29D z-score và 192D ECAPA
        vào PostgreSQL trong cùng một transaction.
        """
        raw_arr = np.asarray(raw_29d, dtype=np.float32)
        z_arr = np.asarray(z_29d, dtype=np.float32)
        vec_192 = np.asarray(emb_192d, dtype=np.float32)
        if len(feature_names) != 29 or raw_arr.shape != (29,) or z_arr.shape != (29,):
            raise ValueError("Vector đặc trưng 29D không hợp lệ.")
        if vec_192.shape != (192,):
            raise ValueError("Vector ECAPA 192D không hợp lệ.")

        cols_raw = ", ".join(feature_names)
        cols_z = ", ".join(f"z_{col}" for col in feature_names)
        placeholders_29d = ", ".join(["%s"] * 29)
        vec_list = [float(x) for x in vec_192]
        bytea_val = psycopg2.Binary(vec_192.tobytes())
        l2_norm = float(np.linalg.norm(vec_192))

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO audio_files (file_name, file_path, duration_s, voiced_pct, sample_rate, channels)
                       VALUES (%s, %s, %s, %s, %s, 1) RETURNING file_id;""",
                    (
                        file_name,
                        file_path,
                        float(metadata["duration_s"]),
                        float(metadata["voiced_pct"]),
                        int(metadata.get("sample_rate", 16000)),
                    ),
                )
                file_id = cur.fetchone()["file_id"]

                cur.execute(
                    f"INSERT INTO acoustic_features_29d (file_id, {cols_raw}) VALUES (%s, {placeholders_29d});",
                    [file_id] + [float(x) for x in raw_arr],
                )
                cur.execute(
                    f"INSERT INTO acoustic_features_zscore_29d (file_id, {cols_z}) VALUES (%s, {placeholders_29d});",
                    [file_id] + [float(x) for x in z_arr],
                )
                cur.execute(
                    """INSERT INTO ecapa_features_192d (file_id, embedding_array, embedding_bytea, norm_l2)
                       VALUES (%s, %s, %s, %s);""",
                    (file_id, vec_list, bytea_val, l2_norm),
                )
            conn.commit()

        return {"file_id": file_id, "file_name": file_name, "file_path": file_path}

    def update_audio_record(
        self,
        file_id,
        new_file_name,
        new_file_path,
        metadata=None,
        raw_29d=None,
        z_29d=None,
        emb_192d=None,
        feature_names=None,
    ):
        """Cập nhật tên/đường dẫn file và (tùy chọn) ghi đè đặc trưng mới vào PostgreSQL."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                if metadata is not None and raw_29d is not None and z_29d is not None and emb_192d is not None:
                    raw_arr = np.asarray(raw_29d, dtype=np.float32)
                    z_arr = np.asarray(z_29d, dtype=np.float32)
                    vec_192 = np.asarray(emb_192d, dtype=np.float32)
                    if len(feature_names) != 29 or raw_arr.shape != (29,) or z_arr.shape != (29,):
                        raise ValueError("Vector đặc trưng 29D không hợp lệ.")
                    if vec_192.shape != (192,):
                        raise ValueError("Vector ECAPA 192D không hợp lệ.")

                    cur.execute(
                        """UPDATE audio_files
                           SET file_name = %s, file_path = %s, duration_s = %s, voiced_pct = %s, sample_rate = %s
                           WHERE file_id = %s RETURNING file_id;""",
                        (
                            new_file_name,
                            new_file_path,
                            float(metadata["duration_s"]),
                            float(metadata["voiced_pct"]),
                            int(metadata.get("sample_rate", 16000)),
                            file_id,
                        ),
                    )
                    if not cur.fetchone():
                        return None

                    set_raw = ", ".join(f"{col} = %s" for col in feature_names)
                    cur.execute(
                        f"UPDATE acoustic_features_29d SET {set_raw} WHERE file_id = %s;",
                        [float(x) for x in raw_arr] + [file_id],
                    )

                    set_z = ", ".join(f"z_{col} = %s" for col in feature_names)
                    cur.execute(
                        f"UPDATE acoustic_features_zscore_29d SET {set_z} WHERE file_id = %s;",
                        [float(x) for x in z_arr] + [file_id],
                    )

                    vec_list = [float(x) for x in vec_192]
                    bytea_val = psycopg2.Binary(vec_192.tobytes())
                    l2_norm = float(np.linalg.norm(vec_192))
                    cur.execute(
                        """UPDATE ecapa_features_192d
                           SET embedding_array = %s, embedding_bytea = %s, norm_l2 = %s
                           WHERE file_id = %s;""",
                        (vec_list, bytea_val, l2_norm, file_id),
                    )
                else:
                    cur.execute(
                        """UPDATE audio_files
                           SET file_name = %s, file_path = %s
                           WHERE file_id = %s RETURNING file_id;""",
                        (new_file_name, new_file_path, file_id),
                    )
                    if not cur.fetchone():
                        return None
            conn.commit()

        return {"file_id": file_id, "file_name": new_file_name, "file_path": new_file_path}

    def delete_audio_record(self, file_id):
        """Xóa bản ghi âm thanh khỏi PostgreSQL (CASCADE sang các bảng đặc trưng)."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM audio_files WHERE file_id = %s RETURNING file_id, file_name;",
                    (file_id,),
                )
                row = cur.fetchone()
            conn.commit()
        return dict(row) if row else None
