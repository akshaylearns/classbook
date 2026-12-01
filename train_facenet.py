"""Fine-tune the FaceNet embedding layer with labeled, locally supplied photos."""

import argparse
import os
import random
from tempfile import NamedTemporaryFile
from pathlib import Path

import torch
from facenet_pytorch import InceptionResnetV1, MTCNN
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from face_recognition import face_crops


def aligned_faces(root, device):
    detector = MTCNN(keep_all=True, device=device)
    groups = {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        faces = []
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
                continue
            try:
                with Image.open(path) as source, torch.no_grad():
                    crops = face_crops(detector, source)
            except OSError:
                print(f"Skipping unreadable image: {path}")
                continue
            if crops is not None and len(crops) == 1:
                faces.append(crops[0].cpu())
        if len(faces) >= 2:
            groups[folder.name] = faces
    if len(groups) < 2:
        raise ValueError(
            "Supply at least two people with two separate, usable single-face photos each."
        )
    return groups


class FaceTriplets(Dataset):
    def __init__(self, groups):
        self.groups = groups
        self.anchors = [(name, i) for name, faces in groups.items() for i in range(len(faces))]

    def __len__(self):
        return len(self.anchors)

    def __getitem__(self, index):
        name, anchor = self.anchors[index]
        faces = self.groups[name]
        positive = (anchor + random.randrange(1, len(faces))) % len(faces)
        other = random.choice([person for person in self.groups if person != name])
        return faces[anchor], faces[positive], random.choice(self.groups[other])


def train(root, output, epochs, seed=42):
    random.seed(seed)
    torch.manual_seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    batches = DataLoader(FaceTriplets(aligned_faces(root, device)), batch_size=8, shuffle=True)
    encoder = InceptionResnetV1(pretrained="vggface2").to(device).eval()
    # A small classroom dataset can adapt the projection while retaining the
    # pretrained convolutional filters and their batch-normalization statistics.
    encoder.requires_grad_(False)
    encoder.last_linear.requires_grad_(True)
    optimizer = torch.optim.Adam(encoder.last_linear.parameters(), lr=0.0001)
    loss_fn = torch.nn.TripletMarginLoss(margin=0.5)
    for epoch in range(epochs):
        loss_sum = 0.0
        for anchor, positive, negative in batches:
            vectors = encoder(torch.cat((anchor, positive, negative)).to(device))
            loss = loss_fn(*vectors.chunk(3))
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            loss_sum += loss.item()
        print(f"Epoch {epoch + 1}/{epochs} · training loss {loss_sum / len(batches):.4f}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        temporary = Path(temp.name)
    try:
        torch.save(encoder.state_dict(), temporary)
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "dataset", type=Path, help="Parent directory containing one photo folder per person"
    )
    parser.add_argument("--output", type=Path, default=Path("instance/facenet_tuned.pth"))
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.epochs < 1 or not args.dataset.is_dir():
        parser.error("Choose an existing dataset folder and at least one training epoch.")
    train(args.dataset, args.output, args.epochs, args.seed)
