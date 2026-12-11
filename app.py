# -*- coding: utf-8 -*-
"""
Web App Backend - Voice Retrieval System (Flask Server)
======================================================
Cung cấp REST API cho hệ thống tìm kiếm giọng nói phụ nữ:
- Tìm kiếm theo file upload (Query-by-Example)
- Tìm kiếm nhanh bằng file mẫu có sẵn trong kho
- Stream file âm thanh WAV trực tiếp cho trình phát web
- Thống kê phân tích CSDL PostgreSQL
"""
import os
import re
import shutil
import sys
import time
import uuid
import json
import argparse
from pathlib import Path
import numpy as np
import soundfile as sf
from flask import Flask, render_template, request, jsonify, send_from_directory
from flask_cors import CORS

# Thiết lập đường dẫn nội bộ Web
CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

# Nạp các module quản trị CSDL và Tìm kiếm từ các package nội bộ của Web
from database.postgres_db_manager import PostgresDatabaseManager
from services.search_engine import VoiceSearchEngine

# Cấu hình thư mục lưu file tạm người dùng upload
UPLOAD_DIR = CURRENT_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
STAGING_DIR = UPLOAD_DIR / "staging"
STAGING_DIR.mkdir(parents=True, exist_ok=True)

# ==============================================================================
# CẤU HÌNH ĐƯỜNG DẪN 1,000 FILE ÂM THANH (LINH HOẠT TRÊN MỌI MÁY TÍNH)
# Thứ tự ưu tiên:
# 1. Tham số dòng lệnh: python app.py --audio-dir "D:/path/to/audio"
# 2. Biến môi trường: AUDIO_DIR
# 3. File cấu hình: config.json {"audio_dir": "..."}
# 4. Các thư mục mặc định: audio_data/, ../ChuanHoa/, samples/
# ==============================================================================
CONFIG_FILE = CURRENT_DIR / "config.json"
custom_audio_dir = None

# Đọc từ config.json nếu có
if CONFIG_FILE.exists():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            if "audio_dir" in cfg and cfg["audio_dir"]:
                custom_audio_dir = Path(cfg["audio_dir"])
    except Exception:
        pass

# Đọc từ biến môi trường
if not custom_audio_dir and os.environ.get("AUDIO_DIR"):
    custom_audio_dir = Path(os.environ["AUDIO_DIR"])

# Đọc từ tham số dòng lệnh CLI
for idx, arg in enumerate(sys.argv):
    if arg in ("--audio-dir", "-a") and idx + 1 < len(sys.argv):
        custom_audio_dir = Path(sys.argv[idx + 1])
        break

AUDIO_DIR_CANDIDATES = [
    custom_audio_dir,
    CURRENT_DIR / "audio_data",
    CURRENT_DIR.parent / "ChuanHoa",
    CURRENT_DIR / "samples"
]

AUDIO_DIR = CURRENT_DIR / "audio_data"
for candidate in AUDIO_DIR_CANDIDATES:
    if candidate and candidate.exists() and any(candidate.glob("*.wav")):
        AUDIO_DIR = candidate
        break

print(f"[*] Thư mục kho dữ liệu âm thanh đang sử dụng: {AUDIO_DIR}")

app = Flask(__name__, template_folder="templates", static_folder="static")
CORS(app)

# Khởi tạo Database Manager và Search Engine
print("=" * 60)
print("Đang khởi động Voice Retrieval Web App Backend...")
db_manager = PostgresDatabaseManager()
search_engine = VoiceSearchEngine(db_manager=db_manager)
print("-> Backend đã kết nối thành công tới PostgreSQL 18!")
print("=" * 60)

@app.route("/")
def index():
    """Trang chủ ứng dụng Web."""
    return render_template("index.html")

@app.route("/api/stats", methods=["GET"])
def get_stats():
    """Lấy số liệu thống kê tổng quan của cơ sở dữ liệu."""
    try:
        stats = db_manager.get_database_stats()
        return jsonify({"success": True, "data": stats})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/search", methods=["POST"])
def search_audio():
    """
    API tìm kiếm giọng nói tương đồng (Query-by-Example).
    Đầu vào: File âm thanh tải lên từ người dùng (multipart/form-data: file)
    """
    try:
        # Lấy tham số tìm kiếm: số lượng Top K, chế độ xếp hạng và khoảng lọc F0
        top_k = int(request.form.get("top_k", 5))
        search_mode = (request.form.get("search_mode") or "ecapa_192d").strip()
        if search_mode not in ("ecapa_192d", "acoustic_29d", "hybrid"):
            return jsonify({"success": False, "error": f"Chế độ tìm kiếm không hợp lệ: {search_mode}"}), 400
        alpha = float(request.form.get("alpha", 0.7))
        alpha = min(1.0, max(0.0, alpha))

        f0_min_raw = (request.form.get("f0_min") or "").strip()
        f0_max_raw = (request.form.get("f0_max") or "").strip()
        f0_filter = None
        if f0_min_raw or f0_max_raw:
            f0_filter = (
                float(f0_min_raw) if f0_min_raw else None,
                float(f0_max_raw) if f0_max_raw else None,
            )

        if "file" not in request.files or request.files["file"].filename == "":
            return jsonify({"success": False, "error": "Vui lòng tải lên một tệp âm thanh hợp lệ (.wav, .mp3)!"}), 400

        audio_file = request.files["file"]
        ext = Path(audio_file.filename).suffix or ".wav"
        unique_name = f"query_{uuid.uuid4().hex[:8]}{ext}"
        temp_audio_path = UPLOAD_DIR / unique_name
        audio_file.save(str(temp_audio_path))
        query_audio_url = f"/api/audio/upload/{unique_name}"

        # Thực thi tìm kiếm bằng VoiceSearchEngine
        search_result = search_engine.search(
            temp_audio_path,
            top_k=top_k,
            f0_filter=f0_filter,
            search_mode=search_mode,
            alpha=alpha,
        )
        
        # Bổ sung link nghe âm thanh cho query và kết quả
        search_result["query_info"]["audio_url"] = query_audio_url
        for r in search_result["top_results"]:
            r["audio_url"] = f"/api/audio/{r['file_name']}"

        return jsonify({"success": True, "data": search_result})

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/audio/<filename>", methods=["GET"])
def stream_dataset_audio(filename):
    """Phát file âm thanh từ kho dữ liệu."""
    candidates = [
        AUDIO_DIR / filename,
        CURRENT_DIR.parent / "ChuanHoa" / filename,
        CURRENT_DIR / "samples" / filename
    ]
    for c in candidates:
        if c.exists():
            return send_from_directory(str(c.parent), c.name, mimetype="audio/wav")
    return jsonify({"error": f"Không tìm thấy tệp audio '{filename}'"}), 404

@app.route("/api/audio/upload/<filename>", methods=["GET"])
def stream_upload_audio(filename):
    """Phát file âm thanh do người dùng vừa tải lên."""
    return send_from_directory(str(UPLOAD_DIR), filename)


@app.route("/api/audio/staging/<filename>", methods=["GET"])
def stream_staging_audio(filename):
    """Phát file âm thanh đã chuẩn hóa đang chờ người dùng xác nhận."""
    return send_from_directory(str(STAGING_DIR), filename, mimetype="audio/wav")


def _sanitize_wav_filename(raw_name):
    """Chuẩn hóa tên file đầu ra thành tên .wav an toàn."""
    base = Path(raw_name or "").name
    stem = Path(base).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    if not stem:
        stem = f"voice_{uuid.uuid4().hex[:8]}"
    return f"{stem}.wav"


def _is_valid_staging_id(staging_id):
    """Kiểm tra định dạng mã phiên staging (chuỗi hex 12-32 ký tự) để tránh path traversal."""
    return bool(re.fullmatch(r"[a-f0-9]{12,32}", staging_id or ""))


def _cleanup_staging(staging_id):
    """Xóa các tệp tạm (.wav, .npz) của phiên chuẩn hóa đã hoàn tất hoặc bị hủy."""
    if not _is_valid_staging_id(staging_id):
        return
    for suffix in (".wav", ".npz"):
        p = STAGING_DIR / f"{staging_id}{suffix}"
        if p.exists():
            p.unlink()


@app.route("/api/database/prepare_add", methods=["POST"])
def prepare_add_audio():
    """
    Bước 1 (Thêm vào CSDL): Chuẩn hóa 16 kHz mono RMS và trích xuất 29D + 192D để xem trước.
    """
    temp_raw_path = None
    try:
        if "file" not in request.files or request.files["file"].filename == "":
            return jsonify({"success": False, "error": "Vui lòng chọn tệp âm thanh (.wav, .mp3)!"}), 400

        audio_file = request.files["file"]
        requested_name = request.form.get("file_name", "").strip() or audio_file.filename
        suggested_name = _sanitize_wav_filename(requested_name)

        # Bước 1: Lưu file upload tạm và chạy chuẩn hóa + trích xuất đặc trưng xem trước
        staging_id = uuid.uuid4().hex[:16]
        ext = Path(audio_file.filename).suffix or ".wav"
        temp_raw_path = STAGING_DIR / f"raw_{staging_id}{ext}"
        audio_file.save(str(temp_raw_path))

        t0 = time.time()
        extract_res = search_engine.extractor.extract_file(
            audio_path=temp_raw_path,
            scaler_mu=search_engine.mu,
            scaler_sigma=search_engine.sigma,
        )
        elapsed_ms = round((time.time() - t0) * 1000, 2)

        # Bước 2: Lưu bản .wav đã chuẩn hóa (16kHz Mono) và vector đặc trưng vào staging để chờ xác nhận
        audio_clean = extract_res["audio_signal"]
        staged_wav_path = STAGING_DIR / f"{staging_id}.wav"
        sf.write(str(staged_wav_path), audio_clean, 16000, subtype="PCM_16")

        meta = extract_res["metadata"]
        raw_29d = extract_res["raw_29d"]
        z_29d = extract_res["z_29d"]
        emb_192d = extract_res["emb_192d"]

        np.savez(
            STAGING_DIR / f"{staging_id}.npz",
            raw_29d=raw_29d,
            z_29d=z_29d,
            emb_192d=emb_192d,
            duration_s=np.float32(meta["duration_s"]),
            voiced_pct=np.float32(meta["voiced_pct"]),
            sample_rate=np.int32(meta.get("sample_rate", 16000)),
            f0_mean=np.float32(meta["f0_mean"]),
            spectral_centroid=np.float32(meta["spectral_centroid"]),
        )

        return jsonify({
            "success": True,
            "data": {
                "staging_id": staging_id,
                "suggested_file_name": suggested_name,
                "already_exists": db_manager.file_exists(suggested_name),
                "preview_audio_url": f"/api/audio/staging/{staging_id}.wav",
                "processing_ms": elapsed_ms,
                "metadata": {
                    "duration_s": round(float(meta["duration_s"]), 2),
                    "voiced_pct": round(float(meta["voiced_pct"]), 2),
                    "sample_rate": int(meta.get("sample_rate", 16000)),
                    "channels": 1,
                    "f0_mean": round(float(meta["f0_mean"]), 2),
                    "spectral_centroid": round(float(meta["spectral_centroid"]), 1),
                },
                "feature_names": search_engine.feature_names,
                "raw_29d": [round(float(v), 4) for v in raw_29d],
                "z_29d": [round(float(v), 4) for v in z_29d],
                "emb_192d": [round(float(v), 4) for v in emb_192d],
                "emb_192d_preview": [round(float(v), 4) for v in emb_192d[:10]],
                "emb_192d_norm": round(float(np.linalg.norm(emb_192d)), 4),
            },
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
    finally:
        if temp_raw_path and temp_raw_path.exists():
            temp_raw_path.unlink()


@app.route("/api/database/confirm_add", methods=["POST"])
def confirm_add_audio():
    """
    Bước 2 (Thêm vào CSDL): Lưu file .wav đã chuẩn hóa vào kho và ghi bản ghi vào PostgreSQL.
    """
    try:
        body = request.get_json(silent=True) or {}
        staging_id = str(body.get("staging_id", "")).strip()
        if not _is_valid_staging_id(staging_id):
            return jsonify({"success": False, "error": "Mã phiên chuẩn hóa không hợp lệ."}), 400

        # Bước 1: Kiểm tra tệp staging đang chờ xác nhận và chống trùng tên file
        staged_wav = STAGING_DIR / f"{staging_id}.wav"
        staged_npz = STAGING_DIR / f"{staging_id}.npz"
        if not staged_wav.exists() or not staged_npz.exists():
            return jsonify({"success": False, "error": "Dữ liệu chờ xác nhận không tồn tại hoặc đã hết hạn."}), 404

        target_name = _sanitize_wav_filename(body.get("file_name", ""))
        if db_manager.file_exists(target_name):
            return jsonify({
                "success": False,
                "error": f"Tên file '{target_name}' đã tồn tại trong CSDL. Vui lòng đổi tên khác.",
            }), 409

        # Bước 2: Nạp lại đặc trưng từ staging, ghi vào PostgreSQL trước rồi mới chuyển .wav vào kho
        with np.load(staged_npz) as npz:
            raw_29d = npz["raw_29d"]
            z_29d = npz["z_29d"]
            emb_192d = npz["emb_192d"]
            metadata = {
                "duration_s": float(npz["duration_s"]),
                "voiced_pct": float(npz["voiced_pct"]),
                "sample_rate": int(npz["sample_rate"]),
            }

        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        dest_wav = AUDIO_DIR / target_name
        rel_path = f"{AUDIO_DIR.name}/{target_name}"
        inserted = db_manager.insert_audio_record(
            file_name=target_name,
            file_path=rel_path,
            metadata=metadata,
            raw_29d=raw_29d,
            z_29d=z_29d,
            emb_192d=emb_192d,
            feature_names=search_engine.feature_names,
        )
        shutil.move(str(staged_wav), str(dest_wav))
        _cleanup_staging(staging_id)

        return jsonify({
            "success": True,
            "data": {
                **inserted,
                "audio_url": f"/api/audio/{target_name}",
            },
        }), 201
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/database/cancel_add", methods=["POST"])
def cancel_add_audio():
    """Hủy phiên chuẩn hóa đang chờ xác nhận và dọn file tạm."""
    body = request.get_json(silent=True) or {}
    _cleanup_staging(str(body.get("staging_id", "")).strip())
    return jsonify({"success": True})

@app.route("/api/database/list", methods=["GET"])
def list_database():
    """Phân trang và lọc theo tên + khoảng giá trị trên PostgreSQL."""
    try:
        page = int(request.args.get("page", 1))
        limit = int(request.args.get("limit", 20))
        offset = (page - 1) * limit
        search = request.args.get("search", "").strip()

        # Xây dựng điều kiện lọc động theo tên file và 4 cặp khoảng giá trị âm học
        clauses = []
        params = []
        if search:
            clauses.append("a.file_name ILIKE %s")
            params.append(f"%{search}%")

        range_specs = [
            ("duration_min", "a.duration_s >= %s"),
            ("duration_max", "a.duration_s <= %s"),
            ("f0_min", "f.pitch_f0_mean >= %s"),
            ("f0_max", "f.pitch_f0_mean <= %s"),
            ("voiced_min", "a.voiced_pct >= %s"),
            ("voiced_max", "a.voiced_pct <= %s"),
            ("centroid_min", "f.spectral_centroid_mean >= %s"),
            ("centroid_max", "f.spectral_centroid_mean <= %s"),
        ]
        for param_name, sql_cond in range_specs:
            raw_val = request.args.get(param_name, "").strip()
            if raw_val != "":
                try:
                    val = float(raw_val)
                except ValueError:
                    return jsonify({"success": False, "error": f"Giá trị '{param_name}' không hợp lệ."}), 400
                clauses.append(sql_cond)
                params.append(val)

        where_clause = ("WHERE " + " AND ".join(clauses)) if clauses else ""

        with db_manager.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""SELECT COUNT(*)
                        FROM audio_files a
                        JOIN acoustic_features_29d f ON a.file_id = f.file_id
                        {where_clause};""",
                    tuple(params),
                )
                total = cur.fetchone()["count"]

                query = f"""
                SELECT a.file_id, a.file_name, a.duration_s, a.voiced_pct,
                       f.pitch_f0_mean, f.spectral_centroid_mean, f.zero_crossing_rate_mean
                FROM audio_files a
                JOIN acoustic_features_29d f ON a.file_id = f.file_id
                {where_clause}
                ORDER BY a.file_id ASC
                LIMIT %s OFFSET %s;
                """
                cur.execute(query, tuple(params + [limit, offset]))
                rows = cur.fetchall()

        items = []
        for r in rows:
            items.append({
                "file_id": r["file_id"],
                "file_name": r["file_name"],
                "duration_s": round(r["duration_s"], 2),
                "voiced_pct": round(r["voiced_pct"], 2),
                "pitch_f0_mean": round(r["pitch_f0_mean"], 2),
                "spectral_centroid_mean": round(r["spectral_centroid_mean"], 1),
                "audio_url": f"/api/audio/{r['file_name']}"
            })

        return jsonify({
            "success": True,
            "total": total,
            "page": page,
            "limit": limit,
            "items": items
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/database/recent", methods=["GET"])
def get_recent_database_files():
    """Lấy danh sách các file âm thanh mới thêm gần đây nhất."""
    try:
        limit = min(max(int(request.args.get("limit", 5)), 1), 20)
        with db_manager.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT a.file_id, a.file_name, a.duration_s, a.voiced_pct, a.created_at,
                              f.pitch_f0_mean, f.spectral_centroid_mean
                       FROM audio_files a
                       JOIN acoustic_features_29d f ON a.file_id = f.file_id
                       ORDER BY a.created_at DESC, a.file_id DESC
                       LIMIT %s;""",
                    (limit,),
                )
                rows = cur.fetchall()

        items = [
            {
                "file_id": r["file_id"],
                "file_name": r["file_name"],
                "duration_s": round(r["duration_s"], 2),
                "voiced_pct": round(r["voiced_pct"], 2),
                "pitch_f0_mean": round(r["pitch_f0_mean"], 2),
                "spectral_centroid_mean": round(r["spectral_centroid_mean"], 1),
                "created_at": r["created_at"].strftime("%d/%m/%Y %H:%M:%S") if r["created_at"] else "",
                "audio_url": f"/api/audio/{r['file_name']}",
            }
            for r in rows
        ]
        return jsonify({"success": True, "items": items})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/database/detail/<int:file_id>", methods=["GET"])
def get_database_detail(file_id):
    """Lấy đầy đủ vector 29D (raw + z-score) và ECAPA 192D cho 1 bản ghi trong CSDL."""
    try:
        row = db_manager.get_audio_detail(file_id)
        if not row:
            return jsonify({"success": False, "error": f"Không tìm thấy file_id={file_id}"}), 404

        feature_names = search_engine.feature_names
        raw_29d = [round(float(row[name]), 4) for name in feature_names]
        z_29d = [round(float(row[f"z_{name}"]), 4) for name in feature_names]
        emb_192d = [round(float(v), 4) for v in row["embedding_array"]]

        return jsonify({
            "success": True,
            "data": {
                "file_id": row["file_id"],
                "file_name": row["file_name"],
                "duration_s": round(float(row["duration_s"]), 2),
                "voiced_pct": round(float(row["voiced_pct"]), 2),
                "f0_mean": round(float(row["pitch_f0_mean"]), 2),
                "spectral_centroid": round(float(row["spectral_centroid_mean"]), 1),
                "audio_url": f"/api/audio/{row['file_name']}",
                "feature_names": feature_names,
                "raw_29d": raw_29d,
                "z_29d": z_29d,
                "emb_192d": emb_192d,
                "emb_192d_norm": round(float(row.get("norm_l2") or 1.0), 4),
            },
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/database/update/<int:file_id>", methods=["PUT"])
def update_database_record(file_id):
    """Sửa tên file âm thanh hoặc thay thế file âm thanh mới (chuẩn hóa + trích xuất lại)."""
    temp_raw_path = None
    try:
        existing = db_manager.get_audio_detail(file_id)
        if not existing:
            return jsonify({"success": False, "error": f"Không tìm thấy file_id={file_id}"}), 404

        old_name = existing["file_name"]
        if request.content_type and "multipart/form-data" in request.content_type:
            raw_name = request.form.get("file_name", "").strip()
            upload_file = request.files.get("file")
        else:
            body = request.get_json(silent=True) or {}
            raw_name = str(body.get("file_name", "")).strip()
            upload_file = None

        target_name = _sanitize_wav_filename(raw_name) if raw_name else old_name
        if target_name != old_name and db_manager.file_exists(target_name):
            return jsonify({
                "success": False,
                "error": f"Tên file '{target_name}' đã tồn tại trong CSDL.",
            }), 409

        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        old_wav = AUDIO_DIR / old_name
        dest_wav = AUDIO_DIR / target_name
        rel_path = f"{AUDIO_DIR.name}/{target_name}"

        # Nếu có file âm thanh mới -> chuẩn hóa, trích xuất lại toàn bộ 29D + 192D rồi cập nhật 4 bảng
        if upload_file and upload_file.filename:
            ext = Path(upload_file.filename).suffix or ".wav"
            temp_raw_path = STAGING_DIR / f"edit_{uuid.uuid4().hex[:12]}{ext}"
            upload_file.save(str(temp_raw_path))

            extract_res = search_engine.extractor.extract_file(
                audio_path=temp_raw_path,
                scaler_mu=search_engine.mu,
                scaler_sigma=search_engine.sigma,
            )
            sf.write(str(dest_wav), extract_res["audio_signal"], 16000, subtype="PCM_16")
            if target_name != old_name and old_wav.exists():
                old_wav.unlink()

            updated = db_manager.update_audio_record(
                file_id=file_id,
                new_file_name=target_name,
                new_file_path=rel_path,
                metadata=extract_res["metadata"],
                raw_29d=extract_res["raw_29d"],
                z_29d=extract_res["z_29d"],
                emb_192d=extract_res["emb_192d"],
                feature_names=search_engine.feature_names,
            )
        else:
            if target_name != old_name and old_wav.exists():
                old_wav.rename(dest_wav)
            updated = db_manager.update_audio_record(
                file_id=file_id,
                new_file_name=target_name,
                new_file_path=rel_path,
            )

        return jsonify({
            "success": True,
            "data": {**updated, "audio_url": f"/api/audio/{target_name}"},
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
    finally:
        if temp_raw_path and temp_raw_path.exists():
            temp_raw_path.unlink()


@app.route("/api/database/delete/<int:file_id>", methods=["DELETE"])
def delete_database_record(file_id):
    """Xóa bản ghi âm thanh khỏi PostgreSQL và xóa file .wav tương ứng."""
    try:
        deleted = db_manager.delete_audio_record(file_id)
        if not deleted:
            return jsonify({"success": False, "error": f"Không tìm thấy file_id={file_id}"}), 404

        wav_path = AUDIO_DIR / deleted["file_name"]
        if wav_path.exists():
            wav_path.unlink()

        return jsonify({"success": True, "data": deleted})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/database/chart_data", methods=["GET"])
def get_chart_data():
    """Lấy dữ liệu biểu đồ phân bố cho tab Thống kê."""
    try:
        with db_manager.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pitch_f0_mean, spectral_centroid_mean, duration_s FROM audio_files a JOIN acoustic_features_29d f ON a.file_id = f.file_id;")
                rows = cur.fetchall()

        f0_vals = [r["pitch_f0_mean"] for r in rows]
        dur_vals = [r["duration_s"] for r in rows]

        return jsonify({
            "success": True,
            "f0_distribution": {
                "bins": ["100-150", "150-180", "180-210", "210-240", "240-270", "270-350"],
                "counts": [
                    len([x for x in f0_vals if 100 <= x < 150]),
                    len([x for x in f0_vals if 150 <= x < 180]),
                    len([x for x in f0_vals if 180 <= x < 210]),
                    len([x for x in f0_vals if 210 <= x < 240]),
                    len([x for x in f0_vals if 240 <= x < 270]),
                    len([x for x in f0_vals if 270 <= x <= 350])
                ]
            },
            "duration_distribution": {
                "bins": ["5.0-6.0s", "6.0-7.0s", "7.0-8.0s", "8.0-10.0s", ">10.0s"],
                "counts": [
                    len([x for x in dur_vals if 5.0 <= x < 6.0]),
                    len([x for x in dur_vals if 6.0 <= x < 7.0]),
                    len([x for x in dur_vals if 7.0 <= x < 8.0]),
                    len([x for x in dur_vals if 8.0 <= x < 10.0]),
                    len([x for x in dur_vals if x >= 10.0])
                ]
            }
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n-> Web Server khởi chạy tại: http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)
