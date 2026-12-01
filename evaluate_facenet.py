"""Evaluate face verification on held-out photos arranged by identity."""
import argparse
from itertools import combinations
from pathlib import Path

import numpy as np
from PIL import Image

from face_recognition import embeddings, match_distance


def pair_counts(samples, threshold):
    genuine = impostor = false_accepts = false_rejects = 0
    for (a, left), (b, right) in combinations(samples, 2):
        accepted = bool(np.linalg.norm(left - right) < threshold)
        if a == b:
            genuine += 1
            false_rejects += int(not accepted)
        else:
            impostor += 1
            false_accepts += int(accepted)
    if not genuine or not impostor:
        raise ValueError("Need both same-person and different-person pairs among usable photos.")
    return false_rejects, genuine, false_accepts, impostor


def evaluate(folder):
    samples = []
    skipped = 0
    for person in sorted(p for p in folder.iterdir() if p.is_dir()):
        for photo in sorted(person.iterdir()):
            if photo.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                continue
            try:
                with Image.open(photo) as image:
                    vectors = embeddings(image)
            except OSError:
                skipped += 1
                continue
            if len(vectors) == 1:
                samples.append((person.name, vectors[0]))
            else:
                skipped += 1
    threshold = match_distance()
    print(f"{len(samples)} usable photos, {skipped} skipped. Distance threshold {threshold:g}.")
    rejected, genuine, accepted, impostor = pair_counts(samples, threshold)
    print(f"False rejection: {rejected}/{genuine} same-person pairs ({rejected/genuine:.1%})")
    print(f"False acceptance: {accepted}/{impostor} different-person pairs ({accepted/impostor:.1%})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        evaluate(args.folder)
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
