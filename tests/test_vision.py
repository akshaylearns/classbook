import os
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from evaluate_facenet import pair_counts
from face_recognition import RecognitionError, face_crops, match_distance, match_vectors


class VisionTests(unittest.TestCase):
    def test_invalid_and_duplicate_enrollments(self):
        unit = np.eye(1, 512, dtype=np.float32)[0]
        valid = {"rollno": 7, "embedding": unit.tobytes()}
        damaged = {"rollno": 9, "embedding": np.full(512, np.nan, dtype=np.float32).tobytes()}
        self.assertEqual(match_vectors([unit], [damaged, valid], 1), [7])
        self.assertEqual(match_vectors([unit], [valid, dict(valid, rollno=8)], 1), [])
        with self.assertRaises(RecognitionError):
            match_vectors([unit], [damaged], 1)

    def test_threshold_and_verification_counts(self):
        left, right = np.eye(2, 512, dtype=np.float32)
        self.assertEqual(pair_counts([("a", left), ("a", left), ("b", right)], 1), (0, 1, 0, 2))
        self.assertEqual(pair_counts([("a", left), ("a", right), ("b", right)], 1), (1, 1, 1, 2))
        with patch.dict(os.environ, CLASSBOOK_MATCH_DISTANCE="nan"), self.assertRaises(RecognitionError):
            match_distance()

    def test_preprocessing_preserves_source(self):
        class ProbeDetector:
            min_face_size = 20
            def __call__(self, image):
                return image.mode, image.size
        photo = Image.new("L", (1200, 600))
        self.assertEqual(face_crops(ProbeDetector(), photo), ("RGB", (960, 480)))
        self.assertEqual(photo.size, (1200, 600))
        self.assertIsNone(face_crops(ProbeDetector(), Image.new("RGB", (19, 19))))
