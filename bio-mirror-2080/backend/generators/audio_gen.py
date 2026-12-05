from __future__ import annotations

import io
import wave

import numpy as np
from scipy.io.wavfile import write

SAMPLE_RATE = 44_100


def _tone_sequence(digits: str, duration: float = 0.36) -> np.ndarray:
    """Encode each digit as a short, distinct pair of audible tones."""
    samples = []
    for digit in digits:
        value = int(digit)
        t = np.arange(int(SAMPLE_RATE * duration), dtype=np.float32) / SAMPLE_RATE
        first = 440 + value * 32
        second = 660 + value * 24
        envelope = np.minimum(1, np.minimum(t * 18, (duration - t) * 18))
        samples.append((0.24 * envelope * (np.sin(2 * np.pi * first * t) + np.sin(2 * np.pi * second * t))).astype(np.float32))
        samples.append(np.zeros(int(SAMPLE_RATE * 0.12), dtype=np.float32))
    return np.concatenate(samples) if samples else np.zeros(1, dtype=np.float32)


def generate_audio(secret: str, decoy: str = "BOT_AUDIO_DECOY") -> bytes:
    """Return an offline stereo WAV with secret in antiphase and decoy in mono."""
    secret_digits = "".join(character for character in secret if character.isdigit()) or "2080"
    secret_signal = _tone_sequence(secret_digits)
    decoy_digits = "".join(character for character in decoy if character.isdigit()) or "1111"
    decoy_signal = _tone_sequence(decoy_digits)
    size = max(len(secret_signal), len(decoy_signal))
    secret_signal = np.pad(secret_signal, (0, size - len(secret_signal)))
    decoy_signal = np.pad(decoy_signal, (0, size - len(decoy_signal)))

    left = 0.5 * (decoy_signal + secret_signal)
    right = 0.5 * (decoy_signal - secret_signal)
    stereo = np.column_stack((left, right))
    pcm = np.clip(stereo * 32767, -32768, 32767).astype(np.int16)

    buffer = io.BytesIO()
    write(buffer, SAMPLE_RATE, pcm)
    return buffer.getvalue()
