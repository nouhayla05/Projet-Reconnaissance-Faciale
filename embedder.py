"""Étape 2 : extraction des caractéristiques avec FaceNet (embeddings 512-D)."""
import numpy as np
import torch
from facenet_pytorch import InceptionResnetV1


class FaceEmbedder:
    def __init__(self, device=None):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model = InceptionResnetV1(pretrained="vggface2").eval().to(self.device)

    @torch.no_grad()
    def embed(self, face_tensor: torch.Tensor) -> np.ndarray:
        """face_tensor (3, 160, 160) -> vecteur numpy de dimension 512."""
        x = face_tensor.unsqueeze(0).to(self.device)
        return self.model(x).squeeze(0).cpu().numpy()
