"""MTCNN face detection and FaceNet matching for an individual class."""

import hashlib
import os
import pickle
from functools import lru_cache
from pathlib import Path
from threading import Lock

MATCH_DISTANCE = 1.0
EMBEDDING_SIZE = 512
inference_lock = Lock()


class RecognitionError(ValueError):
    """A recoverable enrollment or capture problem."""


@lru_cache(maxsize=1)
def model_id():
    checkpoint = os.environ.get("CLASSBOOK_WEIGHTS")
    if not checkpoint:
        return "vggface2"
    try:
        with Path(checkpoint).open("rb") as weights:
            return hashlib.file_digest(weights, "sha256").hexdigest()
    except OSError as error:
        raise RecognitionError(
            "Check the CLASSBOOK_WEIGHTS file path, then restart the app."
        ) from error


@lru_cache(maxsize=1)
def models():
    try:
        import torch
        from facenet_pytorch import InceptionResnetV1, MTCNN

        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        detector = MTCNN(keep_all=True, device=device)
        checkpoint = os.environ.get("CLASSBOOK_WEIGHTS")
        if checkpoint:
            state = torch.load(checkpoint, map_location="cpu", weights_only=True)
            encoder = InceptionResnetV1(classify=False)
            encoder.load_state_dict({k: v for k, v in state.items() if not k.startswith("logits.")})
        else:
            encoder = InceptionResnetV1(pretrained="vggface2")
        encoder = encoder.eval().to(device)
        return detector, encoder, device
    except (ImportError, OSError, RuntimeError, EOFError, pickle.UnpicklingError, AttributeError) as error:
        raise RecognitionError(
            "The face model could not load. Check the installation and the first-run model download."
        ) from error


def face_crops(detector, image):
    """Prepare the same RGB, standardized MTCNN crops for training and inference."""
    from PIL import ImageOps

    prepared = ImageOps.exif_transpose(image).convert("RGB")
    prepared.thumbnail((960, 960))
    if min(prepared.size) < detector.min_face_size:
        return None
    return detector(prepared)


def embeddings(image):
    """Return one normalized float32 vector for every detected face."""
    with inference_lock:
        detector, encoder, device = models()
        import torch

        with torch.inference_mode():
            faces = face_crops(detector, image)
            if faces is None:
                return []
            return encoder(faces.to(device)).cpu().numpy()


def enroll(stream):
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(stream) as original:
            photo = ImageOps.exif_transpose(original).convert("RGB")
    except (OSError, UnidentifiedImageError, ValueError) as error:
        raise RecognitionError("Choose a readable photo in JPEG or PNG format.") from error
    vectors = embeddings(photo)
    if len(vectors) != 1:
        raise RecognitionError(
            "Use a photo with just your face, looking toward the camera in good light."
        )
    photo.thumbnail((960, 960))
    return photo, vectors[0].tobytes()


def match_distance():
    try:
        distance = float(os.environ.get("CLASSBOOK_MATCH_DISTANCE", MATCH_DISTANCE))
        if 0 < distance <= 2:
            return distance
    except ValueError:
        pass
    raise RecognitionError("Set CLASSBOOK_MATCH_DISTANCE to a number above 0 and at most 2.")


def match_vectors(probes, candidates, threshold):
    import numpy as np

    roster = []
    for row in candidates:
        blob = row["embedding"]
        if not isinstance(blob, bytes) or len(blob) != EMBEDDING_SIZE * 4:
            continue
        vector = np.frombuffer(blob, dtype=np.float32)
        if np.isfinite(vector).all() and np.isclose(np.linalg.norm(vector), 1, atol=0.01):
            roster.append((row["rollno"], vector))
    if not roster:
        raise RecognitionError("No usable enrollment for this class and model. Enroll a photo or use the manual register.")
    ids, vectors = zip(*roster)
    gallery = np.stack(vectors)
    matches = set()
    for probe in probes:
        distances = np.linalg.norm(gallery - probe, axis=1)
        nearest = distances.argmin()
        if distances[nearest] < threshold and np.count_nonzero(distances == distances[nearest]) == 1:
            matches.add(ids[nearest])
    return sorted(matches)


def recognize_frame(encoded, candidates):
    import cv2
    import numpy as np
    from PIL import Image

    if not encoded:
        raise RecognitionError("The camera sent an empty frame.")
    frame = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise RecognitionError("The camera frame could not be read. Try again.")
    photo = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    threshold = match_distance()
    if not candidates:
        raise RecognitionError("No photos enrolled for this class and model. Use the manual register.")
    return match_vectors(embeddings(photo), candidates, threshold)
