"""CPU inference for the exact benchmark U-Net station fusion architecture."""
from functools import lru_cache
import numpy as np
from scipy.special import expit
import torch
from torch import nn
from torch.nn import functional as F


def block(a, b):
    return nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.GroupNorm(4, b), nn.SiLU(),
                         nn.Conv2d(b, b, 3, padding=1), nn.GroupNorm(4, b), nn.SiLU())


class UNetEncoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.e1, self.e2, self.b = block(12, 8), block(8, 16), block(16, 32)
        self.d2, self.d1 = block(48, 16), block(24, 8)

    def forward(self, x):
        a = self.e1(x.flatten(1, 2))
        b = self.e2(F.max_pool2d(a, 2))
        c = self.b(F.max_pool2d(b, 2))
        d = self.d2(torch.cat([F.interpolate(c, size=b.shape[-2:], mode='bilinear', align_corners=False), b], 1))
        e = self.d1(torch.cat([F.interpolate(d, size=a.shape[-2:], mode='bilinear', align_corners=False), a], 1))
        return torch.cat([e.mean((2, 3)), e.amax((2, 3)), e[:, :, 31:33, 31:33].mean((2, 3))], 1)


class Fusion(nn.Module):
    def __init__(self, tab_dim, heads):
        super().__init__()
        self.radar = UNetEncoder()
        self.tab = nn.Sequential(nn.Linear(tab_dim, 64), nn.SiLU(), nn.Dropout(.15), nn.Linear(64, 32), nn.SiLU())
        self.head = nn.Sequential(nn.Linear(56, 48), nn.SiLU(), nn.Dropout(.15), nn.Linear(48, heads*3))
        self.heads = heads

    def forward(self, x, tab):
        return self.head(torch.cat([self.radar(x), self.tab(tab)], 1)).reshape(-1, self.heads, 3)


@lru_cache(maxsize=2)
def load_checkpoint(path):
    checkpoint = torch.load(path, map_location='cpu', weights_only=True)
    if checkpoint['kind'] != 'U-Net':
        raise ValueError('Selected checkpoint is not U-Net')
    state = checkpoint['state_dict']
    horizons = checkpoint['metadata']['horizons_minutes']
    model = Fusion(state['tab.0.weight'].shape[1], len(horizons))
    model.load_state_dict(state, strict=True)
    model.eval()
    return model, horizons, checkpoint['calibrators']


def predict_checkpoint(path, radar, tab, minutes, spec):
    model, horizons, calibrators = load_checkpoint(path)
    if minutes not in horizons or radar.shape != (len(tab), 6, 2, 64, 64):
        raise ValueError('Selected checkpoint/input horizon or radar shape mismatch')
    if not np.isfinite(radar).all() or not np.isfinite(tab).all():
        raise ValueError('Nonfinite selected neural inputs')
    j = horizons.index(minutes)
    if spec['rain_calibrator'] != calibrators[j]['rain']:
        raise ValueError('Checkpoint and published probability calibration differ')
    torch.set_num_threads(2)
    with torch.inference_mode():
        logits = model(torch.as_tensor(radar), torch.as_tensor(tab)).numpy()[:, j]
    c = calibrators[j]['rain']
    p = expit(c['coef']*logits[:, 1]+c['intercept'])
    amount = p*np.expm1(np.minimum(np.log(501), np.logaddexp(0, logits[:, 2])))
    # This is the benchmark "raw" observation fusion. No validation amount scaling,
    # cumulative maximum, or clipping to another horizon may be added here.
    return p, amount
