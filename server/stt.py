"""
Speech-to-Text via Whisper.cpp.
Accepts raw 16kHz 16-bit mono PCM bytes, wraps them in a WAV header,
runs the whisper.cpp binary, and returns the transcript string.
"""

import os
import struct
import subprocess
import tempfile


# ---------------------------------------------------------------------------
# WAV header helpers
# ---------------------------------------------------------------------------

def _build_wav_header(pcm_len: int, sample_rate: int = 16000, channels: int = 1, bits: int = 16) -> bytes:
    """Return a 44-byte WAV header for the given raw PCM parameters."""
    byte_rate = sample_rate * channels * bits // 8
    block_align = channels * bits // 8
    data_chunk_size = pcm_len
    riff_chunk_size = 36 + data_chunk_size

    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_chunk_size,
        b"WAVE",
        b"fmt ",
        16,            # PCM sub-chunk size
        1,             # AudioFormat = PCM
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits,
        b"data",
        data_chunk_size,
    )


def _is_silent(pcm_bytes: bytes, threshold: int = 500) -> bool:
    """Return True if the audio is effectively silent (all samples near zero)."""
    if len(pcm_bytes) < 2:
        return True
    # Sample every 64th 16-bit sample for speed
    total = 0
    count = 0
    for i in range(0, len(pcm_bytes) - 1, 128):
        sample = struct.unpack_from("<h", pcm_bytes, i)[0]
        total += abs(sample)
        count += 1
    return count == 0 or (total // count) < threshold


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def transcribe_audio(audio_bytes: bytes) -> str:
    """
    Transcribe raw 16kHz 16-bit mono PCM (or a complete WAV file) using
    Whisper.cpp.  Returns an empty string for empty or silent audio.

    Environment variables:
      WHISPER_BIN   – path to the whisper.cpp main binary
                      (default: ./whisper-cpp/main)
      WHISPER_MODEL – path to the GGML model file
                      (default: models/ggml-base.en.bin)
    """
    if not audio_bytes:
        return ""

    # Detect whether the caller already sent a WAV file (starts with "RIFF")
    if audio_bytes[:4] == b"RIFF":
        wav_bytes = audio_bytes
        # Extract raw PCM for silence detection (skip 44-byte header)
        pcm_for_check = audio_bytes[44:]
    else:
        # Raw PCM — check silence before paying the subprocess cost
        if _is_silent(audio_bytes):
            return ""
        wav_bytes = _build_wav_header(len(audio_bytes)) + audio_bytes
        pcm_for_check = audio_bytes

    if _is_silent(pcm_for_check):
        return ""

    whisper_bin = os.environ.get("WHISPER_BIN", "./whisper-cpp/main")
    model_path = os.environ.get("WHISPER_MODEL", "models/ggml-base.en.bin")

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as wav_file:
        wav_file.write(wav_bytes)
        wav_path = wav_file.name

    # whisper.cpp writes <input>.txt alongside the input file when --output-txt is used
    txt_path = wav_path + ".txt"

    try:
        result = subprocess.run(
            [whisper_bin, "-m", model_path, "-f", wav_path, "--output-txt", "-otxt"],
            capture_output=True,
            text=True,
            timeout=60,
        )

        # Prefer the output text file; fall back to stdout
        if os.path.exists(txt_path):
            with open(txt_path, "r", encoding="utf-8") as f:
                transcript = f.read().strip()
        else:
            transcript = result.stdout.strip()

        return transcript

    except FileNotFoundError:
        # whisper.cpp binary not installed — return empty (caller handles fallback)
        return ""
    except subprocess.TimeoutExpired:
        return ""
    finally:
        if os.path.exists(wav_path):
            os.unlink(wav_path)
        if os.path.exists(txt_path):
            os.unlink(txt_path)
