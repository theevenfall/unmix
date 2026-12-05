"""wav2vec 2.0 as Meta's MMS forced-alignment model is built, inference only.

Written for its checkpoint (torchaudio's MMS_FA, "ctc_alignment_mling_uroman"):
the module and attribute names below are that state_dict's keys, so they must
not be renamed (a strict load fails). torchaudio itself is not used: its last
release (2.11) pins an older torch than the app's.

16 kHz mono in, one frame per 20 ms out: log-probabilities over `LABELS`
(letters.py, which needs no torch).
"""

import torch
import torch.nn.functional as F
from torch import nn

from .letters import _CONV, _DROPPED

_KEEP = [i for i in range(31) if i not in _DROPPED]
_DIM = 1024
_HEADS = 16
_LAYERS = 24
_FF = 4096
_POS_KERNEL = 128
_POS_GROUPS = 16


class _ConvBlock(nn.Module):
    def __init__(self, cin, cout, kernel, stride):
        super().__init__()
        self.conv = nn.Conv1d(cin, cout, kernel, stride=stride, bias=True)
        self.layer_norm = nn.LayerNorm(cout)

    def forward(self, x):
        x = self.conv(x)
        x = self.layer_norm(x.transpose(-2, -1)).transpose(-2, -1)
        return F.gelu(x)


class _FeatureExtractor(nn.Module):
    def __init__(self):
        super().__init__()
        blocks, cin = [], 1
        for cout, kernel, stride in _CONV:
            blocks.append(_ConvBlock(cin, cout, kernel, stride))
            cin = cout
        self.conv_layers = nn.ModuleList(blocks)

    def forward(self, x):  # (B, samples) -> (B, frames, 512)
        x = x.unsqueeze(1)
        for block in self.conv_layers:
            x = block(x)
        return x.transpose(1, 2)


class _FeatureProjection(nn.Module):
    def __init__(self):
        super().__init__()
        self.layer_norm = nn.LayerNorm(_CONV[-1][0])
        self.projection = nn.Linear(_CONV[-1][0], _DIM)

    def forward(self, x):
        return self.projection(self.layer_norm(x))


class _PosConv(nn.Module):
    """Convolutional position embedding with weight norm over the kernel axis
    (kept as the checkpoint's weight_g and weight_v)."""

    def __init__(self):
        super().__init__()
        self.conv = nn.Module()
        self.conv.weight_g = nn.Parameter(torch.ones(1, 1, _POS_KERNEL))
        self.conv.weight_v = nn.Parameter(
            torch.zeros(_DIM, _DIM // _POS_GROUPS, _POS_KERNEL)
        )
        self.conv.bias = nn.Parameter(torch.zeros(_DIM))

    def forward(self, x):  # (B, T, C)
        v = self.conv.weight_v
        weight = self.conv.weight_g * v / v.norm(dim=(0, 1), keepdim=True)
        y = F.conv1d(
            x.transpose(1, 2),
            weight,
            self.conv.bias,
            padding=_POS_KERNEL // 2,
            groups=_POS_GROUPS,
        )
        y = y[..., :-1]  # an even kernel pads one frame too many
        return F.gelu(y).transpose(1, 2)


class _Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.q_proj = nn.Linear(_DIM, _DIM)
        self.k_proj = nn.Linear(_DIM, _DIM)
        self.v_proj = nn.Linear(_DIM, _DIM)
        self.out_proj = nn.Linear(_DIM, _DIM)

    def forward(self, x):
        b, t, _ = x.shape

        def heads(y):
            return y.view(b, t, _HEADS, _DIM // _HEADS).transpose(1, 2)

        y = F.scaled_dot_product_attention(
            heads(self.q_proj(x)), heads(self.k_proj(x)), heads(self.v_proj(x))
        )
        return self.out_proj(y.transpose(1, 2).reshape(b, t, _DIM))


class _FeedForward(nn.Module):
    def __init__(self):
        super().__init__()
        self.intermediate_dense = nn.Linear(_DIM, _FF)
        self.output_dense = nn.Linear(_FF, _DIM)

    def forward(self, x):
        return self.output_dense(F.gelu(self.intermediate_dense(x)))


class _Layer(nn.Module):
    """A pre-norm transformer layer."""

    def __init__(self):
        super().__init__()
        self.attention = _Attention()
        self.layer_norm = nn.LayerNorm(_DIM)
        self.feed_forward = _FeedForward()
        self.final_layer_norm = nn.LayerNorm(_DIM)

    def forward(self, x):
        x = x + self.attention(self.layer_norm(x))
        return x + self.feed_forward(self.final_layer_norm(x))


class _Transformer(nn.Module):
    def __init__(self):
        super().__init__()
        self.pos_conv_embed = _PosConv()
        self.layers = nn.ModuleList(_Layer() for _ in range(_LAYERS))
        self.layer_norm = nn.LayerNorm(_DIM)

    def forward(self, x):
        x = x + self.pos_conv_embed(x)
        for layer in self.layers:
            x = layer(x)
        return self.layer_norm(x)


class _Encoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.feature_projection = _FeatureProjection()
        self.transformer = _Transformer()

    def forward(self, x):
        return self.transformer(self.feature_projection(x))


class Wav2Vec2(nn.Module):
    def __init__(self):
        super().__init__()
        self.feature_extractor = _FeatureExtractor()
        self.encoder = _Encoder()
        self.aux = nn.Linear(_DIM, 31)

    def forward(self, waveform):
        """(B, samples) at 16 kHz -> (B, frames, len(LABELS)) log-probabilities."""
        x = F.layer_norm(waveform, waveform.shape[-1:])  # the model's own input norm
        logits = self.aux(self.encoder(self.feature_extractor(x)))
        return torch.log_softmax(logits[..., _KEEP], dim=-1)
