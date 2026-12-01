"""MTCNN face detection and FaceNet matching for an individual class."""

import hashlib
import os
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
    except (ImportError, OSError, RuntimeError) as error:
        raise RecognitionError(
            "The face model could not load. Check the installation and the first-run model download."
        ) from error


def embeddings(image):
    """Return one normalized float32 vector for every detected face."""
    with inference_lock:
        detector, encoder, device = models()
        import torch

        image.thumbnail((960, 960))
        if min(image.size) < 20:
            return []
        with torch.inference_mode():
            faces = detector(image)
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
    return photo, vectors[0].tobytes()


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
    roster = [
        (row["rollno"], np.frombuffer(row["embedding"], dtype=np.float32))
        for row in candidates
        if row["embedding"] and len(row["embedding"]) == EMBEDDING_SIZE * 4
    ]
    if not roster:
        raise RecognitionError(
            "No one in this class has enrolled a face photo yet. Use the manual register."
        )
    ids, vectors = zip(*roster)
    gallery = np.stack(vectors)
    matches = set()
    for vector in embeddings(photo):
        distances = np.linalg.norm(gallery - vector, axis=1)
        nearest = distances.argmin()
        if distances[nearest] < MATCH_DISTANCE:
            matches.add(ids[nearest])
    return sorted(matches)
