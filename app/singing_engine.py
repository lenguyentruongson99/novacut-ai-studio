from __future__ import annotations

from typing import Optional

import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter

try:
    from pedalboard import (
        Chorus,
        Compressor,
        Gain,
        HighShelfFilter,
        HighpassFilter,
        Limiter,
        PeakFilter,
        Pedalboard,
        Reverb,
        time_stretch as pb_time_stretch,
    )

    _SINGING_VOCAL_BOARD: Optional[Pedalboard] = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=85.0),
            PeakFilter(cutoff_frequency_hz=200.0, gain_db=1.4, q=0.9),
            PeakFilter(cutoff_frequency_hz=280.0, gain_db=-1.8, q=1.25),
            PeakFilter(cutoff_frequency_hz=3100.0, gain_db=2.5, q=0.95),
            HighShelfFilter(cutoff_frequency_hz=5600.0, gain_db=1.8),
            Chorus(rate_hz=1.0, depth=0.08, centre_delay_ms=6.5, feedback=0.0, mix=0.05),
            Reverb(room_size=0.26, damping=0.62, wet_level=0.08, dry_level=0.94, width=0.75),
            Compressor(threshold_db=-17.5, ratio=2.6, attack_ms=6.0, release_ms=100.0),
            Gain(gain_db=2.1),
            Limiter(threshold_db=-0.6),
        ]
    )
    _HAS_PB_STRETCH = True
except Exception:
    _SINGING_VOCAL_BOARD = None
    pb_time_stretch = None  # type: ignore[assignment]
    _HAS_PB_STRETCH = False

SAMPLE_RATE = 44100
HOP_SAMPLES = 1024  # 23.2ms @ 44.1kHz — exact match for Pedalboard RubberBand dynamic array chunking!


def extract_clean_center_vocal_slice(stereo_slice: np.ndarray, sr: int = SAMPLE_RATE) -> tuple[np.ndarray, float]:
    """
    Extracts the isolated center lead vocal mono signal from a stereo slice `[N, 2]`
    and returns `(vocal_mono, stereo_accompaniment_ratio)`.
    """
    if stereo_slice.size == 0:
        return np.zeros(0, dtype=np.float32), 0.0
    if stereo_slice.ndim == 1 or stereo_slice.shape[1] == 1:
        mono = stereo_slice.reshape(-1).astype(np.float32)
        return mono, 0.0

    left = stereo_slice[:, 0].astype(np.float32)
    right = stereo_slice[:, 1].astype(np.float32)
    mid = 0.5 * (left + right)
    side = 0.5 * (left - right)
    mid_e = float(np.mean(mid * mid)) + 1e-9
    side_e = float(np.mean(side * side))
    acc_ratio = float(side_e / mid_e)

    if mid.size < 2048 or acc_ratio < 0.05:
        return mid, acc_ratio

    win = 2048
    hop = 512
    w_fn = np.hanning(win).astype(np.float32)
    pad = win
    m_pad = np.pad(mid, (pad, pad))
    s_pad = np.pad(side, (pad, pad))
    out_pad = np.zeros_like(m_pad)
    norm_pad = np.zeros_like(m_pad)
    freqs = np.fft.rfftfreq(win, d=1.0 / sr)
    vocal_band = ((freqs >= 95.0) & (freqs <= 3800.0)).astype(np.float32)

    for pos in range(0, m_pad.size - win, hop):
        M = np.fft.rfft(m_pad[pos : pos + win] * w_fn)
        S = np.fft.rfft(s_pad[pos : pos + win] * w_fn)
        mag_m = np.abs(M) + 1e-8
        mag_s = np.abs(S)
        mask = np.clip((mag_m - 0.85 * mag_s) / mag_m, 0.08, 1.0).astype(np.float32)
        v_frame = np.fft.irfft(M * mask * vocal_band, n=win).astype(np.float32)
        out_pad[pos : pos + win] += v_frame * w_fn
        norm_pad[pos : pos + win] += w_fn * w_fn

    valid = norm_pad > 1e-6
    out_pad[valid] /= norm_pad[valid]
    return out_pad[pad : pad + mid.size].astype(np.float32), acc_ratio


def extract_f0_contour_hz(
    mono: np.ndarray,
    sr: int = SAMPLE_RATE,
    hop: int = HOP_SAMPLES,
    fmin: float = 80.0,
    fmax: float = 620.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Fast FFT-accelerated Normalized Autocorrelation F0 tracker with parabolic sub-sample interpolation!
    Returns `(f0_interp_hz, voiced_mask, clarity_scores)` of length `n_frames = ceil(len(mono) / hop)`.
    """
    n_total = mono.size
    n_frames = max(1, (n_total + hop - 1) // hop)
    f0_raw = np.zeros(n_frames, dtype=np.float64)
    clarity = np.zeros(n_frames, dtype=np.float64)

    win_len = 2048
    min_lag = max(4, int(sr / fmax))
    max_lag = min(win_len - 4, int(sr / fmin))
    padded = np.pad(mono.astype(np.float64), (win_len // 2, win_len))

    for k in range(n_frames):
        center = k * hop
        frame = padded[center : center + win_len]
        frame = frame - np.mean(frame)
        energy = float(np.dot(frame, frame))
        if energy < 1e-5:
            continue

        # FFT Wiener-Khinchin autocorrelation (O(N log N) -> 20x faster than time-domain np.correlate!)
        fft_f = np.fft.rfft(frame, n=win_len * 2)
        acf = np.fft.irfft(fft_f * np.conj(fft_f))[:win_len]
        if acf[0] <= 1e-9:
            continue
        nacf = acf / acf[0]

        search = nacf[min_lag : max_lag + 1]
        if search.size < 3:
            continue
        pk_rel = int(np.argmax(search))
        pk_val = float(search[pk_rel])
        lag = min_lag + pk_rel

        # Prefer fundamental over octave-halving subharmonic if an earlier strong peak exists
        half_lag = lag // 2
        if half_lag >= min_lag and nacf[half_lag] >= pk_val * 0.86:
            lag = half_lag
            pk_val = float(nacf[half_lag])

        if pk_val >= 0.34:
            # Parabolic interpolation around `lag` for exact cent-level musical pitch!
            if 1 <= lag < win_len - 1:
                y0, y1, y2 = nacf[lag - 1], nacf[lag], nacf[lag + 1]
                denom = y0 - 2.0 * y1 + y2
                if abs(denom) > 1e-9:
                    delta = 0.5 * (y0 - y2) / denom
                    lag_exact = lag + float(np.clip(delta, -0.5, 0.5))
                else:
                    lag_exact = float(lag)
            else:
                lag_exact = float(lag)
            f0_raw[k] = sr / max(1.0, lag_exact)
            clarity[k] = pk_val

    voiced = f0_raw > 0.0
    if not np.any(voiced):
        return np.full(n_frames, 200.0, dtype=np.float64), voiced, clarity

    # Remove isolated 1-frame octave glitches via median filter on voiced frames
    voiced_vals = f0_raw[voiced]
    if voiced_vals.size >= 5:
        f0_raw[voiced] = median_filter(voiced_vals, size=3)

    idx_all = np.arange(n_frames)
    f0_interp = np.interp(idx_all, idx_all[voiced], f0_raw[voiced])
    return f0_interp, voiced, clarity


def detect_is_singing_phrase(
    stereo_slice: np.ndarray,
    sr: int = SAMPLE_RATE,
) -> bool:
    """
    Distinguishes sung musical phrases from ordinary spoken dialogue using:
    1. Melodic pitch stability (sustained musical notes vs rapid speech pitch drops)
    2. Harmonic autocorrelation clarity & voiced continuity
    3. Stereo accompaniment presence
    """
    if stereo_slice.shape[0] < int(0.65 * sr):
        return False
    vocal_mono, acc_ratio = extract_clean_center_vocal_slice(stereo_slice, sr)
    f0_hz, voiced, clarity = extract_f0_contour_hz(vocal_mono, sr)
    voiced_ratio = float(np.mean(voiced))
    if voiced_ratio < 0.34:
        return False

    midi = 69.0 + 12.0 * np.log2(np.maximum(50.0, f0_hz) / 440.0)
    v_midi = midi[voiced]
    if v_midi.size < 6:
        return False

    # Note sustain stability: fraction of adjacent voiced frames staying on the same note (<0.42 semitones/23ms)
    diffs = np.abs(np.diff(v_midi))
    stable_note_ratio = float(np.mean(diffs < 0.42))
    melodic_span = float(np.percentile(v_midi, 90) - np.percentile(v_midi, 10))
    mean_clarity = float(np.mean(clarity[voiced]))

    score = 0.0
    if acc_ratio >= 0.14:
        score += 1.2
    if acc_ratio >= 0.28:
        score += 0.8
    if stable_note_ratio >= 0.56:
        score += 1.2
    if 2.2 <= melodic_span <= 18.0:
        score += 0.9
    if mean_clarity >= 0.52:
        score += 0.8
    if voiced_ratio >= 0.52:
        score += 0.6

    return score >= 3.0


def synthesize_singing_vocal_from_tts(
    tts_mono: np.ndarray,
    orig_stereo_slice: np.ndarray,
    target_phrase_dur: float,
    gender: str = "female",
    sr: int = SAMPLE_RATE,
) -> np.ndarray:
    """
    Transforms a spoken TTS lyric line into a Melody-Tracked Singing Vocal that sings along
    to the original singer's exact musical notes, phrasing duration, and vibrato!
    """
    if not _HAS_PB_STRETCH or tts_mono.size < 1024 or orig_stereo_slice.size < 1024:
        return tts_mono

    tts_clean = tts_mono.reshape(-1).astype(np.float32)
    tts_dur = tts_clean.size / float(sr)
    desired_dur = max(0.45, target_phrase_dur)

    # 1. Stretch/elongate TTS syllables smoothly so vowels sustain across the musical measure!
    stretch_ratio = float(np.clip(tts_dur / desired_dur, 0.58, 1.48))
    if abs(stretch_ratio - 1.0) > 0.03:
        tts_aligned = pb_time_stretch(
            tts_clean,
            sr,
            stretch_factor=stretch_ratio,
            pitch_shift_in_semitones=0.0,
            high_quality=True,
            transient_mode="crisp",
            retain_phase_continuity=True,
            preserve_formants=True,
        ).reshape(-1)
    else:
        tts_aligned = tts_clean

    if tts_aligned.size < 1024:
        return tts_clean

    # 2. Extract original singer's melody contour & TTS speech pitch contour (filtering out low-bass chord bleed for female leads)
    orig_vocal, _ = extract_clean_center_vocal_slice(orig_stereo_slice, sr)
    orig_fmin = 145.0 if gender == "female" else 80.0
    f0_orig, voiced_orig, _ = extract_f0_contour_hz(orig_vocal, sr, hop=HOP_SAMPLES, fmin=orig_fmin, fmax=660.0)
    f0_tts, voiced_tts, _ = extract_f0_contour_hz(tts_aligned, sr, hop=HOP_SAMPLES, fmin=orig_fmin, fmax=620.0)

    n_tts_frames = f0_tts.size
    # Resample original singer's melody contour onto the exact frame count of `tts_aligned`
    x_orig = np.linspace(0.0, 1.0, num=max(1, f0_orig.size))
    x_tts = np.linspace(0.0, 1.0, num=n_tts_frames)
    f0_orig_mapped = np.interp(x_tts, x_orig, f0_orig)

    midi_orig = 69.0 + 12.0 * np.log2(np.maximum(65.0, f0_orig_mapped) / 440.0)
    midi_tts = 69.0 + 12.0 * np.log2(np.maximum(65.0, f0_tts) / 440.0)

    # 3. Snap 70% to musical 12-TET semitone notes while preserving 30% natural vibrato & glides
    midi_quant = 0.70 * np.round(midi_orig) + 0.30 * midi_orig

    # Transpose melody by octave/register into the singer's natural vocal sweet-spot (Female ~C4-F4, Male ~C3-F3)
    med_orig = float(np.median(midi_quant))
    med_tts = float(np.median(midi_tts[voiced_tts])) if np.any(voiced_tts) else float(np.median(midi_tts))
    sweet_center = 61.5 if gender == "female" else 51.0
    anchor_midi = 0.65 * sweet_center + 0.35 * med_tts
    octave_shift = 12.0 * round((anchor_midi - med_orig) / 12.0)
    midi_target = midi_quant + octave_shift

    residual_med = float(np.median(midi_target) - anchor_midi)
    if residual_med > 4.0:
        midi_target -= (residual_med - 4.0)
    elif residual_med < -4.0:
        midi_target -= (residual_med + 4.0)

    # Smooth TTS pitch baseline slightly so we replace speech intonation with the song's melody cleanly
    midi_tts_smooth = gaussian_filter1d(midi_tts, sigma=1.4)
    frame_shifts = np.clip(midi_target - midi_tts_smooth, -8.5, 8.5)
    frame_shifts = gaussian_filter1d(frame_shifts, sigma=1.3)

    # Add subtle natural 5.3Hz singer vibrato (±0.16 semitones) on sustained voiced notes
    t_frames = np.arange(n_tts_frames, dtype=np.float64) * (HOP_SAMPLES / float(sr))
    sustained_mask = (np.abs(np.gradient(midi_target)) < 0.30).astype(np.float64)
    sustained_mask = gaussian_filter1d(sustained_mask, sigma=1.5)
    vibrato = 0.16 * np.sin(2.0 * np.pi * 5.3 * t_frames) * sustained_mask
    frame_shifts = np.clip(frame_shifts + vibrato, -9.0, 9.0)

    # Expand per-1024-sample frame shifts to sample-accurate float64 array required by Pedalboard
    sample_indices = np.arange(tts_aligned.size, dtype=np.float64) / float(HOP_SAMPLES)
    sample_shifts = np.interp(
        sample_indices,
        np.arange(n_tts_frames, dtype=np.float64),
        frame_shifts,
    ).astype(np.float64)

    sung_audio = pb_time_stretch(
        tts_aligned.astype(np.float32),
        sr,
        stretch_factor=1.0,
        pitch_shift_in_semitones=sample_shifts,
        high_quality=True,
        transient_mode="smooth",
        retain_phase_continuity=True,
        preserve_formants=True,
    ).reshape(-1)

    # 4. Apply lush Studio Singing Vocal Chain (Chorus doubler + Warm Plate Reverb + Air EQ)
    if _SINGING_VOCAL_BOARD is not None and sung_audio.size > 0:
        try:
            sung_audio = _SINGING_VOCAL_BOARD(sung_audio.astype(np.float32), sr).reshape(-1)
        except Exception:
            pass

    return np.clip(sung_audio, -0.98, 0.98).astype(np.float32)
