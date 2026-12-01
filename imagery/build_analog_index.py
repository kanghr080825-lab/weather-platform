"""Build the five nearest neighbors for each converted KMA chart on a CUDA GPU."""

import argparse
import json
import sqlite3
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision.models import ResNet18_Weights, resnet18
from torchvision.transforms.functional import pil_to_tensor


FILENAME = re.compile(r"(?:kim_)?sfc3_anlden_pa4_(\d{10})_isobars_HL\.png", re.I)


class Charts(Dataset):
    def __init__(self, root, expected):
        files = {}
        for path in sorted(root.rglob("*.png")):
            match = FILENAME.fullmatch(path.name)
            if match:
                stamp = match[1]
                if stamp in files:
                    raise ValueError(f"Duplicate UTC timestamp: {stamp}")
                files[stamp] = path
        if len(files) != expected:
            raise ValueError(f"Found {len(files):,} charts in {root}; expected {expected:,}")
        self.items = sorted(files.items())

    def __len__(self):
        return len(self.items)

    def __getitem__(self, index):
        _, path = self.items[index]
        with Image.open(path) as source:
            layer = source.convert("RGBA")
        canvas = Image.new("RGBA", layer.size, "white")
        canvas.alpha_composite(layer)
        canvas.thumbnail((224, 224), Image.Resampling.LANCZOS)
        image = Image.new("RGB", (224, 224), "white")
        image.paste(canvas.convert("RGB"), ((224 - canvas.width) // 2, (224 - canvas.height) // 2))
        return pil_to_tensor(image)


@torch.inference_mode()
def build_index(source, output, expected=6572, workers=2, feature_db=None):
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU unavailable. Select a GPU in Colab's runtime settings.")
    print(torch.cuda.get_device_name(), flush=True)
    data = Charts(Path(source), expected)
    loader = DataLoader(data, batch_size=64, num_workers=workers, pin_memory=True)
    model = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1)
    model.fc = torch.nn.Identity()
    model.eval().cuda()
    mean = torch.tensor([.485, .456, .406], device="cuda")[None, :, None, None]
    std = torch.tensor([.229, .224, .225], device="cuda")[None, :, None, None]
    embeddings = []
    for step, batch in enumerate(loader):
        images = batch.to(device="cuda", dtype=torch.float32, non_blocking=True) / 255
        embeddings.append(torch.nn.functional.normalize(model((images - mean) / std), dim=1))
        if step % 10 == 0 or step + 1 == len(loader):
            print(f"{min((step + 1) * loader.batch_size, len(data)):,}/{len(data):,}", flush=True)

    vectors = torch.cat(embeddings)
    stamps = [stamp for stamp, _ in data.items]
    if feature_db is not None:
        feature_db = Path(feature_db)
        feature_db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(feature_db) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS analog_chart_features (
                chart_time TEXT NOT NULL, chart_type TEXT NOT NULL,
                model_version TEXT NOT NULL, feature_vector BLOB NOT NULL,
                dimensions INTEGER NOT NULL, image_path TEXT NOT NULL,
                image_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(chart_time, chart_type, model_version))""")
            db.executemany("""INSERT INTO analog_chart_features
                (chart_time,chart_type,model_version,feature_vector,dimensions,image_path,image_hash)
                VALUES (?,?,?,?,?,?,?) ON CONFLICT(chart_time,chart_type,model_version)
                DO UPDATE SET feature_vector=excluded.feature_vector, dimensions=excluded.dimensions,
                image_path=excluded.image_path,image_hash=excluded.image_hash,created_at=CURRENT_TIMESTAMP""",
                [(stamp, 'surface', 'resnet18-imagenet1k-v1-isobars-HL-v1',
                  vector.numpy().astype('<f4').tobytes(), 512, str(path.relative_to(Path(source))),
                  hashlib.sha256(path.read_bytes()).hexdigest())
                 for (stamp,path),vector in zip(data.items,vectors.cpu())])
            assert db.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
    hours = torch.tensor([
        int(datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=timezone.utc).timestamp()) // 3600
        for stamp in stamps
    ], device="cuda")
    neighbors = {}
    for start in range(0, len(stamps), 512):
        similarity = vectors[start:start + 512] @ vectors.T
        nearby = (hours[start:start + similarity.shape[0], None] - hours).abs() <= 24
        similarity.masked_fill_(nearby, -torch.inf)
        scores, indices = similarity.topk(min(5, len(stamps) - 1), dim=1)
        for stamp, ranks, values in zip(stamps[start:start + 512], indices.tolist(), scores.tolist()):
            neighbors[stamp] = [[stamps[rank], round(min(score, 1.0), 6)]
                                for rank, score in zip(ranks, values) if score != -float("inf")]

    output = Path(output)
    temporary = output.with_suffix(output.suffix + ".tmp")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_text(json.dumps({"method": "ResNet-18", "neighbors": neighbors}, separators=(",", ":")),
                         encoding="utf-8")
    temporary.replace(output)
    print(f"Saved {len(neighbors):,} charts to {output}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing the converted PNGs")
    parser.add_argument("output", type=Path, help="Output index.json")
    parser.add_argument("--expected", type=int, default=6572)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--feature-db", type=Path, help="Observation SQLite database for persistent chart features")
    args = parser.parse_args()
    build_index(args.source, args.output, args.expected, args.workers, args.feature_db)
