"""
Text-to-Speech via Piper TTS.
Runs the `piper` binary locally — no API key, no subscription.
Returns raw 16kHz 16-bit mono PCM bytes.
"""

import subprocess
import os
import logging

logger = logging.getLogger(__name__)


def synthesize_speech(text: str, voice: str = "en_US-lessac-medium") -> tuple[bytes, bool]:
    """
    Run Piper TTS and return (pcm_bytes, fallback_flag).

    - pcm_bytes: raw 16kHz 16-bit mono PCM audio, or b"" on failure
    - fallback_flag: True when Piper is unavailable or fails

    Environment variables:
      PIPER_BIN        path to the piper binary (default: "piper")
      PIPER_VOICES_DIR directory containing .onnx voice models (default: "voices")
    """
    if not text:
        return b"", False

    piper_bin = os.environ.get("PIPER_BIN", "piper")
    voices_dir = os.environ.get("PIPER_VOICES_DIR", "voices")
    model_path = os.path.join(voices_dir, f"{voice}.onnx")

    # Check model file exists before invoking the binary
    if not os.path.isfile(model_path):
        logger.warning("Piper voice model not found: %s — using fallback", model_path)
        return b"", True

    try:
        result = subprocess.run(
            [piper_bin, "--model", model_path, "--output-raw"],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=30,
        )
        if result.returncode != 0:
            logger.warning(
                "Piper exited with code %d: %s",
                result.returncode,
                result.stderr.decode("utf-8", errors="replace"),
            )
            return b"", True

        return result.stdout, False

    except FileNotFoundError:
        logger.warning("Piper binary not found at '%s' — using fallback", piper_bin)
        return b"", True
    except subprocess.TimeoutExpired:
        logger.warning("Piper timed out synthesizing text — using fallback")
        return b"", True
    except Exception as exc:  # noqa: BLE001
        logger.error("Unexpected Piper error: %s", exc)
        return b"", True
