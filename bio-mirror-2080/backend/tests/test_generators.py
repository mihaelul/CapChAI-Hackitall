import io
import unittest

import numpy as np
from PIL import Image
from scipy.io import wavfile

from generators.audio_gen import SAMPLE_RATE, _tone_sequence, generate_audio
from generators.image_gen import INSTRUCTION, generate_image


class GeneratorTests(unittest.TestCase):
    def test_stereo_downmix_cancels_secret_and_preserves_decoy(self):
        sample_rate, stereo = wavfile.read(io.BytesIO(generate_audio("2080")))
        self.assertEqual(sample_rate, SAMPLE_RATE)
        expected_decoy = _tone_sequence("1111") * 0.5 * 32767
        mono = stereo.astype(np.float32).mean(axis=1)
        np.testing.assert_allclose(mono, expected_decoy, atol=1)

    def test_image_contains_low_contrast_instruction_and_metadata(self):
        image = Image.open(io.BytesIO(generate_image()))
        self.assertEqual(image.info["vision_instruction"], INSTRUCTION)
        pixels = np.asarray(image)
        self.assertTrue(np.any(np.all(pixels == (253, 253, 253), axis=2)))
        self.assertEqual(tuple(pixels[0, 0]), (255, 255, 255))


if __name__ == "__main__":
    unittest.main()
