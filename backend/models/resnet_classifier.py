"""
models/resnet_classifier.py
---------------------------
Optional ResNet-18 Page-Level Classifier Comparison Module.

Implements the 4-class CNN architecture for page classification:
    - text_heavy
    - table_heavy
    - figure_heavy
    - mixed_layout

As required in Phase 5:
- Retained as a separate evaluation and comparison model.
- NOT executed in the primary production pipeline.
- If a trained checkpoint (.pth) is not present in the repository,
  reports this clearly and continues safely without errors.
"""

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CLASSES = ["text_heavy", "table_heavy", "figure_heavy", "mixed_layout"]
CHECKPOINT_DEFAULT_NAMES = [
    "resnet18_page_classifier.pth",
    "resnet18_best.pth",
    "resnet18.pth",
    "page_classifier_resnet18.pt",
]


def find_resnet_checkpoint() -> Path | None:
    """Search project directories for a trained ResNet-18 checkpoint file."""
    search_dirs = [
        Path(__file__).resolve().parent,
        Path(__file__).resolve().parent.parent / "storage" / "models",
        Path(__file__).resolve().parent.parent / "storage",
        Path(__file__).resolve().parent.parent,
    ]
    for d in search_dirs:
        if not d.exists():
            continue
        for name in CHECKPOINT_DEFAULT_NAMES:
            cand = d / name
            if cand.exists():
                return cand
        for pth in d.glob("*.pth"):
            if "resnet" in pth.name.lower():
                return pth
    return None


class ResNet18PageClassifier:
    """PyTorch ResNet-18 4-class document page classifier for model comparison."""

    def __init__(self, checkpoint_path: str | Path | None = None, device: str = "cpu") -> None:
        self.device = device
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path else find_resnet_checkpoint()
        self.model = None
        self.classes = CLASSES

        if self.checkpoint_path and self.checkpoint_path.exists():
            self._load_model()
        else:
            logger.info(
                "ResNet-18 checkpoint not located in repository. "
                "ResNet-18 comparison model is inactive."
            )

    def is_available(self) -> bool:
        return self.model is not None

    def _load_model(self) -> None:
        try:
            import torch
            import torch.nn as nn
            from torchvision import models

            # Standard ResNet-18 adapted for 4 page categories
            model = models.resnet18(weights=None)
            num_ftrs = model.fc.in_features
            model.fc = nn.Linear(num_ftrs, len(self.classes))

            state = torch.load(self.checkpoint_path, map_location=self.device)
            if "state_dict" in state:
                state = state["state_dict"]
            model.load_state_dict(state)
            model.to(self.device)
            model.eval()
            self.model = model
            logger.info("ResNet-18 page classifier loaded successfully from %s", self.checkpoint_path)
        except Exception as exc:
            logger.warning("Could not load ResNet-18 checkpoint from %s: %s", self.checkpoint_path, exc)
            self.model = None

    def predict(self, image_input: Any) -> dict[str, Any] | None:
        """Predict page category from a PIL image or numpy array."""
        if not self.is_available():
            return None

        import torch
        from torchvision import transforms
        from PIL import Image

        if not isinstance(image_input, Image.Image):
            image_input = Image.fromarray(image_input).convert("RGB")
        else:
            image_input = image_input.convert("RGB")

        transform = transforms.Compose([
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ])

        tensor = transform(image_input).unsqueeze(0).to(self.device)
        with torch.no_grad():
            logits = self.model(tensor)
            probs = torch.softmax(logits, dim=1).squeeze(0).cpu().tolist()

        pred_idx = int(torch.argmax(logits, dim=1).item())
        pred_class = self.classes[pred_idx]

        return {
            "predicted_class": pred_class,
            "probabilities": {cls_name: round(probs[i], 4) for i, cls_name in enumerate(self.classes)},
            "confidence": round(probs[pred_idx], 4),
        }
