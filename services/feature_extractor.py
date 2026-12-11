# -*- coding: utf-8 -*-
"""
Trích xuất đặc trưng âm thanh cho truy vấn trực tuyến.

Phần 29D tương thích với thuật toán NumPy/YIN trong TrichXuat_3.py;
embedding ECAPA-TDNN được giữ nguyên để tương thích với cơ sở dữ liệu.
"""
import os
from pathlib import Path

import librosa
import numpy as np
import torch
import torch.nn.functional as F

SR = 16000
TARGET_SR = SR
TARGET_RMS = 0.1
RAW_DIR = r"C:\K1N4\DPT\TongHop\1\clips"
PROCESSED_DIR = r"C:\K1N4\DPT\TongHop\1\ChuanHoa"
N_FFT = 512
FRAME_LEN = 400
HOP = 160
N_MELS = 40
N_MFCC = 12
USE_PREEMPHASIS = True
PREEMPH = 0.97
F0_MIN, F0_MAX = 75.0, 500.0
YIN_FRAME = 1024
YIN_THRESHOLD = 0.15
ROLLOFF_PCT = 0.85

FEATURE_NAMES = (
    [f"mfcc_mean_{i}" for i in range(1, N_MFCC + 1)]
    + [f"mfcc_std_{i}" for i in range(1, N_MFCC + 1)]
    + [
        "pitch_f0_mean",
        "pitch_f0_std",
        "spectral_centroid_mean",
        "spectral_rolloff_mean",
        "zero_crossing_rate_mean",
    ]
)


def preprocess_audio(file_path, target_sr=TARGET_SR, target_rms=TARGET_RMS, raise_on_error=False):
    """Nạp file âm thanh về Mono, 16 kHz và chuẩn hóa âm lượng (RMS Normalization)."""
    try:
        y, _ = librosa.load(str(file_path), sr=target_sr, mono=True)
        if len(y) == 0:
            if raise_on_error:
                raise ValueError(f"File âm thanh rỗng hoặc không giải mã được: {file_path}")
            return None

        rms = np.sqrt(np.mean(y ** 2))
        if rms > 0:
            y_normalized = y * (target_rms / rms)
        else:
            y_normalized = y
        return y_normalized
    except Exception as e:
        if raise_on_error:
            raise
        print(f"\n[Lỗi] Không xử lý được file {file_path}: {e}")
        return None


def preprocess_directory(raw_dir=RAW_DIR, processed_dir=PROCESSED_DIR, target_sr=TARGET_SR, target_rms=TARGET_RMS):
    """Chuẩn hóa hàng loạt file .mp3 trong raw_dir và lưu thành .wav PCM 16-bit vào processed_dir."""
    import soundfile as sf
    from tqdm import tqdm

    os.makedirs(processed_dir, exist_ok=True)
    raw_files = sorted(
        p for p in Path(raw_dir).iterdir()
        if p.is_file() and p.suffix.lower() == ".mp3"
    )
    print(f"Bắt đầu xử lý {len(raw_files)} file .mp3...")

    success_count = 0
    for file_path in tqdm(raw_files):
        save_name = f"{file_path.stem}.wav"
        save_path = Path(processed_dir) / save_name
        audio_clean = preprocess_audio(file_path, target_sr=target_sr, target_rms=target_rms)
        if audio_clean is not None:
            sf.write(str(save_path), audio_clean, target_sr, subtype="PCM_16")
            success_count += 1

    print(f"\nHoàn tất! Đã lưu {success_count} file vào thư mục: '{processed_dir}'")
    return success_count


def frame_signal(y, frame_length, hop_length, center=True, pad_mode="constant"):
    """Chia tín hiệu 1D thành các khung chồng lấn có độ dài frame_length và bước nhảy hop_length."""
    y = np.asarray(y, dtype=np.float64)
    # Bù biên hai đầu để tâm khung đầu/cuối trùng với rìa tín hiệu
    if center:
        left = frame_length // 2
        right = frame_length // 2
        if pad_mode == "reflect" and len(y) > 1:
            y = np.pad(y, (left, right), mode="reflect")
        elif pad_mode == "edge":
            y = np.pad(y, (left, right), mode="edge")
        else:
            y = np.pad(y, (left, right), mode="constant")

    # Đảm bảo tín hiệu đủ dài cho ít nhất 1 khung
    if len(y) < frame_length:
        y = np.pad(y, (0, frame_length - len(y)))

    # Dùng stride để cắt khung nhanh mà không lặp thủ công
    n_frames = 1 + (len(y) - frame_length) // hop_length
    shape = (n_frames, frame_length)
    strides = (y.strides[0] * hop_length, y.strides[0])
    return np.lib.stride_tricks.as_strided(
        y, shape=shape, strides=strides, writeable=False
    ).copy()


def hamming_window(length):
    """Tạo cửa sổ Hamming để giảm rò rỉ phổ khi biến đổi FFT."""
    n = np.arange(length, dtype=np.float64)
    return 0.54 - 0.46 * np.cos(2.0 * np.pi * n / max(1, length - 1))


def stft_magnitude(y, n_fft=N_FFT, frame_length=FRAME_LEN, hop_length=HOP):
    """Tính phổ biên độ STFT bằng FFT trên các khung tín hiệu đã nhân cửa sổ Hamming."""
    # Đặt cửa sổ Hamming 400 mẫu vào giữa khung FFT 512 điểm (zero-padding hai đầu)
    frames = frame_signal(y, n_fft, hop_length, center=True, pad_mode="constant")
    win = hamming_window(frame_length)
    window = np.zeros(n_fft, dtype=np.float64)
    start = (n_fft - frame_length) // 2
    window[start:start + frame_length] = win
    return np.abs(np.fft.rfft(frames * window[None, :], n=n_fft, axis=1))


def hz_to_mel_htk(hz):
    """Chuyển đổi tần số từ thang tuyến tính Hz sang thang cảm nhận Mel (HTK)."""
    return 2595.0 * np.log10(1.0 + np.asarray(hz) / 700.0)


def mel_to_hz_htk(mel):
    """Chuyển đổi tần số từ thang Mel (HTK) ngược về thang Hz."""
    return 700.0 * (10.0 ** (np.asarray(mel) / 2595.0) - 1.0)


def mel_filterbank(sr=SR, n_fft=N_FFT, n_mels=N_MELS):
    """Xây dựng ngân hàng bộ lọc tam giác Mel gồm n_mels dải tần."""
    f_min, f_max = 0.0, sr / 2.0
    mel_points = np.linspace(
        hz_to_mel_htk(f_min), hz_to_mel_htk(f_max), n_mels + 2
    )
    hz_points = mel_to_hz_htk(mel_points)
    fft_freqs = np.linspace(0.0, sr / 2.0, n_fft // 2 + 1)

    filters = np.zeros((n_mels, len(fft_freqs)), dtype=np.float64)
    for m in range(n_mels):
        left, center, right = hz_points[m:m + 3]
        rising = (
            (fft_freqs - left) / (center - left)
            if center > left
            else np.zeros_like(fft_freqs)
        )
        falling = (
            (right - fft_freqs) / (right - center)
            if right > center
            else np.zeros_like(fft_freqs)
        )
        filters[m] = np.maximum(0.0, np.minimum(rising, falling))
        filters[m] *= 2.0 / max(right - left, 1e-12)
    return filters


def dct_type_2_ortho(x, n_coeffs):
    """Biến đổi Cosine rời rạc (DCT-II trực giao) để tách n_coeffs hệ số Cepstral."""
    x = np.asarray(x, dtype=np.float64)
    n = x.shape[-1]
    k = np.arange(n_coeffs, dtype=np.float64)[:, None]
    i = np.arange(n, dtype=np.float64)[None, :]
    basis = np.cos(np.pi / n * (i + 0.5) * k)
    basis[0] *= np.sqrt(1.0 / n)
    if n_coeffs > 1:
        basis[1:] *= np.sqrt(2.0 / n)
    return np.matmul(x, basis.T)


def power_to_db(power, amin=1e-10, top_db=80.0):
    """Chuyển đổi năng lượng phổ sang thang logarit decibel (dB) và giới hạn dải động."""
    db = 10.0 * np.log10(np.maximum(amin, power))
    if top_db is not None and db.size:
        db = np.maximum(db, np.max(db) - top_db)
    return db


def pre_emphasis(y, coef=PREEMPH):
    """Lọc tiền nhấn mạnh (Pre-emphasis) để tăng cường thành phần tần số cao."""
    y = np.asarray(y, dtype=np.float64)
    if len(y) < 2:
        return y.copy()
    return np.concatenate(([y[0]], y[1:] - coef * y[:-1]))


def extract_mfcc(y):
    """Trích xuất 12 hệ số MFCC (C1-C12, bỏ C0) qua các khung thời gian."""
    # Bước 1: Tiền nhấn mạnh & cắt khung tín hiệu
    x = pre_emphasis(y) if USE_PREEMPHASIS else np.asarray(y, dtype=np.float64)
    frames = frame_signal(x, N_FFT, HOP, center=True, pad_mode="constant")
    win = hamming_window(FRAME_LEN)
    window = np.zeros(N_FFT, dtype=np.float64)
    start = (N_FFT - FRAME_LEN) // 2
    window[start:start + FRAME_LEN] = win

    # Bước 2: Biến đổi FFT tính phổ năng lượng -> qua 40 bộ lọc Mel -> log dB
    spectrum = np.fft.rfft(frames * window[None, :], n=N_FFT, axis=1)
    power = np.abs(spectrum) ** 2
    mel_energy = np.matmul(power, mel_filterbank().T)
    log_mel = power_to_db(mel_energy)

    # Bước 3: Biến đổi DCT và giữ 12 hệ số C1-C12 (loại bỏ C0 năng lượng tổng)
    coeffs = dct_type_2_ortho(log_mel, N_MFCC + 1)
    return coeffs[:, 1:N_MFCC + 1].T


def yin_frame_f0(frame, sr=SR, fmin=F0_MIN, fmax=F0_MAX,
                 threshold=YIN_THRESHOLD):
    """Ước lượng tần số cơ bản F0 (Hz) của một khung tín hiệu bằng thuật toán YIN."""
    frame = np.asarray(frame, dtype=np.float64)
    # Loại bỏ thành phần một chiều (DC) và bỏ qua khung im lặng
    frame = frame - np.mean(frame)
    if np.max(np.abs(frame)) < 1e-7:
        return np.nan

    # Quy đổi dải tìm kiếm F0 [fmin, fmax] sang khoảng độ trễ tau (mẫu)
    min_tau = max(2, int(np.floor(sr / fmax)))
    max_tau = min(len(frame) - 2, int(np.ceil(sr / fmin)))
    if max_tau <= min_tau:
        return np.nan

    # Bước 1: Tính hàm sai phân bình phương theo độ trễ tau
    diff = np.zeros(max_tau + 1, dtype=np.float64)
    for tau in range(1, max_tau + 1):
        delta = frame[:-tau] - frame[tau:]
        diff[tau] = np.dot(delta, delta)

    # Bước 2: Chuẩn hóa sai phân trung bình tích lũy (CMND) để tránh thiên vị tau nhỏ
    cmnd = np.ones(max_tau + 1, dtype=np.float64)
    running = 0.0
    for tau in range(1, max_tau + 1):
        running += diff[tau]
        cmnd[tau] = diff[tau] * tau / running if running > 0 else 1.0

    # Bước 3: Tìm cực tiểu đầu tiên dưới ngưỡng threshold (chu kỳ cơ bản)
    candidates = np.where(cmnd[min_tau:max_tau + 1] < threshold)[0]
    if candidates.size:
        tau = int(candidates[0] + min_tau)
        while tau + 1 <= max_tau and cmnd[tau + 1] < cmnd[tau]:
            tau += 1
    else:
        tau = int(np.argmin(cmnd[min_tau:max_tau + 1]) + min_tau)
        if cmnd[tau] > 0.35:
            return np.nan

    # Bước 4: Nội suy parabol để tinh chỉnh tau chính xác dưới mức 1 mẫu
    if 1 <= tau < max_tau:
        a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]
        denom = a - 2.0 * b + c
        tau_refined = (
            tau + 0.5 * (a - c) / denom
            if abs(denom) > 1e-12
            else float(tau)
        )
    else:
        tau_refined = float(tau)

    if tau_refined <= 0:
        return np.nan
    f0 = sr / tau_refined
    return float(f0) if fmin <= f0 <= fmax else np.nan


def extract_f0(y):
    """Tính chuỗi giá trị F0 và mặt nạ khung hữu thanh trên toàn bộ tín hiệu."""
    frames = frame_signal(y, YIN_FRAME, HOP, center=True, pad_mode="reflect")
    values = np.array([yin_frame_f0(frame) for frame in frames], dtype=np.float64)
    return values, np.isfinite(values)


def extract_spectral_features(y):
    """Tính Spectral Centroid, Spectral Rolloff (85%) và Zero-Crossing Rate trung bình."""
    mag = stft_magnitude(y)
    freqs = np.linspace(0.0, SR / 2.0, mag.shape[1])

    # 1. Spectral Centroid: trọng tâm phân bố tần số theo biên độ phổ
    mag_sum = np.sum(mag, axis=1)
    centroid = np.divide(
        np.sum(mag * freqs[None, :], axis=1),
        mag_sum,
        out=np.zeros_like(mag_sum),
        where=mag_sum > 1e-12,
    )

    # 2. Spectral Rolloff: tần số ngưỡng tích lũy đủ 85% tổng biên độ phổ
    cumulative = np.cumsum(mag, axis=1)
    thresholds = ROLLOFF_PCT * mag_sum
    rolloff = np.zeros(len(mag), dtype=np.float64)
    for i in range(len(mag)):
        if mag_sum[i] > 1e-12:
            idx = int(np.searchsorted(cumulative[i], thresholds[i], side="left"))
            rolloff[i] = freqs[min(idx, len(freqs) - 1)]

    # 3. Zero-Crossing Rate: tỷ lệ số lần đổi dấu của sóng âm trong mỗi khung
    z_frames = frame_signal(y, FRAME_LEN, HOP, center=True, pad_mode="edge")
    signs = np.sign(z_frames)
    crossings = np.sum(signs[:, 1:] != signs[:, :-1], axis=1)
    zcr = crossings / FRAME_LEN
    return float(np.mean(centroid)), float(np.mean(rolloff)), float(np.mean(zcr))


class FeatureExtractor:
    """Bộ trích xuất đặc trưng lai (29D âm học vật lý + 192D ECAPA-TDNN) cho truy vấn và nạp dữ liệu."""

    def __init__(self, ecapa_model_dir=None, device="cpu"):
        """Khởi tạo cấu hình thiết bị và định vị thư mục mô hình ECAPA-TDNN."""
        self.device = device
        self.ecapa_model = None

        current_dir = Path(__file__).resolve().parent
        web_root = current_dir.parent
        project_root = web_root.parent
        if ecapa_model_dir is None:
            candidates = [
                web_root / "pretrained_models" / "spkrec-ecapa-voxceleb",
                project_root / "pretrained_models" / "spkrec-ecapa-voxceleb",
                Path("pretrained_models/spkrec-ecapa-voxceleb"),
            ]
            self.ecapa_model_dir = next(
                (path for path in candidates if (path / "embedding_model.ckpt").exists()),
                web_root / "pretrained_models" / "spkrec-ecapa-voxceleb",
            )
        else:
            self.ecapa_model_dir = Path(ecapa_model_dir)

    def _init_ecapa_model(self):
        """Nạp mô hình pretrained SpeechBrain ECAPA-TDNN khi lần đầu sử dụng (lazy loading)."""
        if self.ecapa_model is not None:
            return

        try:
            from speechbrain.inference.speaker import EncoderClassifier
        except ImportError:
            from speechbrain.pretrained import EncoderClassifier

        kwargs = {
            "source": "speechbrain/spkrec-ecapa-voxceleb",
            "savedir": str(self.ecapa_model_dir).replace("\\", "/"),
            "run_opts": {"device": self.device},
        }
        try:
            from speechbrain.utils.fetching import LocalStrategy
            self.ecapa_model = EncoderClassifier.from_hparams(
                local_strategy=LocalStrategy.COPY, **kwargs
            )
        except (ImportError, TypeError):
            self.ecapa_model = EncoderClassifier.from_hparams(**kwargs)

    def load_audio(self, audio_path, peak_norm=False):
        """Decode to mono/16 kHz and match ChuanHoa.py's RMS normalization."""
        y = preprocess_audio(
            audio_path, target_sr=SR, target_rms=TARGET_RMS, raise_on_error=True
        )

        if peak_norm:
            peak = np.max(np.abs(y))
            if peak > 0:
                y = y / peak
        return y.astype(np.float32, copy=False)

    def extract_29d(self, y, default_f0_mean=197.6, default_f0_std=25.0):
        """Trích xuất vector đặc trưng âm học 29 chiều và metadata cơ bản của tín hiệu."""
        mfcc = extract_mfcc(y)
        mfcc_mean = np.mean(mfcc, axis=1)
        mfcc_std = np.std(mfcc, axis=1)

        f0, voiced = extract_f0(y)
        if np.any(voiced):
            f0_mean = float(np.mean(f0[voiced]))
            f0_std = float(np.std(f0[voiced]))
        else:
            f0_mean, f0_std = default_f0_mean, default_f0_std

        centroid, rolloff, zcr = extract_spectral_features(y)
        vec_29d = np.concatenate([
            mfcc_mean,
            mfcc_std,
            [f0_mean, f0_std, centroid, rolloff, zcr],
        ]).astype(np.float32)
        if vec_29d.shape != (29,):
            raise RuntimeError(f"Vector 29D sai kích thước: {vec_29d.shape}")

        return vec_29d, {
            "duration_s": float(len(y) / SR),
            "voiced_pct": 100.0 * float(np.mean(voiced)) if len(voiced) else 0.0,
            "sample_rate": SR,
            "f0_mean": f0_mean,
            "spectral_centroid": centroid,
        }

    def extract_ecapa(self, y):
        """Trích xuất vector embedding sinh trắc học 192 chiều (chuẩn hóa L2 = 1.0)."""
        self._init_ecapa_model()
        with torch.no_grad():
            signal = torch.from_numpy(y).float().unsqueeze(0)
            if self.device != "cpu":
                signal = signal.to(self.device)
            embedding = self.ecapa_model.encode_batch(signal).squeeze()
            embedding = F.normalize(embedding, p=2, dim=-1)
            return embedding.cpu().numpy().astype(np.float32)

    def extract_file(self, audio_path, scaler_mu=None, scaler_sigma=None, peak_norm=False):
        """Tiền xử lý file âm thanh và trích xuất đồng thời 29D raw, 29D Z-Score và ECAPA 192D."""
        y = self.load_audio(audio_path, peak_norm=peak_norm)
        raw_29d, meta = self.extract_29d(y)

        z_29d = None
        if scaler_mu is not None and scaler_sigma is not None:
            safe_sigma = np.where(scaler_sigma == 0, 1.0, scaler_sigma)
            z_29d = ((raw_29d - scaler_mu) / safe_sigma).astype(np.float32)

        emb_192d = self.extract_ecapa(y)
        return {
            "metadata": meta,
            "raw_29d": raw_29d,
            "z_29d": z_29d,
            "emb_192d": emb_192d,
            "audio_signal": y,
        }
