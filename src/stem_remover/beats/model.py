"""The Beat This! network (Foscarin, Schlüter and Widmer, ISMIR 2024), for inference.

Vendored from CPJKU/beat_this 1.1.0 (beat_this/model/beat_tracker.py and
beat_this/model/roformer.py, MIT; see THIRD_PARTY_NOTICES.md), trimmed to what
the final0 checkpoint runs: no plain head, no PartialRoformer, no weight init,
no compiled-model key handling. The modules' and attributes' names are the
checkpoint's state_dict keys: don't rename them (the load is strict). Dropout
layers stay (at 0) because their places in the Sequentials number the keys.
"""

from collections import OrderedDict

import torch
import torch.nn.functional as F
from einops import rearrange
from einops.layers.torch import Rearrange
from rotary_embedding_torch import RotaryEmbedding
from torch import nn

# final0's hyperparameters (its checkpoint's "hyper_parameters").
SPECT_DIM = 128
TRANSFORMER_DIM = 512
FF_MULT = 4
N_LAYERS = 6
HEAD_DIM = 32
STEM_DIM = 32


class RMSNorm(nn.Module):
    def __init__(self, size, dim=-1):
        super().__init__()
        self.scale = size**0.5
        self.gamma = nn.Parameter(torch.ones((size,) + (1,) * (abs(dim) - 1)))
        self.dim = dim

    def forward(self, x):
        return F.normalize(x, dim=self.dim) * self.scale * self.gamma


class FeedForward(nn.Module):
    def __init__(self, dim, mult=4):
        super().__init__()
        inner = int(dim * mult)
        self.activation = nn.GELU()
        self.net = nn.Sequential(
            RMSNorm(dim),
            nn.Linear(dim, inner),
            self.activation,
            nn.Dropout(0.0),
            nn.Linear(inner, dim),
            nn.Dropout(0.0),
        )

    def forward(self, x):
        return self.net(x)


class Attention(nn.Module):
    def __init__(self, dim, heads, dim_head, rotary_embed):
        super().__init__()
        self.heads = heads
        inner = heads * dim_head
        self.rotary_embed = rotary_embed
        self.norm = RMSNorm(dim)
        self.to_qkv = nn.Linear(dim, inner * 3, bias=False)
        self.to_gates = nn.Linear(dim, heads)
        self.to_out = nn.Sequential(nn.Linear(inner, dim, bias=False), nn.Dropout(0.0))

    def forward(self, x):
        x = self.norm(x)
        q, k, v = rearrange(
            self.to_qkv(x), "b n (qkv h d) -> qkv b h n d", qkv=3, h=self.heads
        )
        q = self.rotary_embed.rotate_queries_or_keys(q)
        k = self.rotary_embed.rotate_queries_or_keys(k)
        out = F.scaled_dot_product_attention(q, k, v)
        gates = self.to_gates(x)
        out = out * rearrange(gates, "b n h -> b h n 1").sigmoid()
        return self.to_out(rearrange(out, "b h n d -> b n (h d)"))


class Transformer(nn.Module):
    def __init__(self, dim, depth, heads, dim_head, rotary_embed, ff_mult):
        super().__init__()
        self.layers = nn.ModuleList(
            nn.ModuleList(
                [
                    Attention(dim, heads, dim_head, rotary_embed),
                    FeedForward(dim, ff_mult),
                ]
            )
            for _ in range(depth)
        )
        self.norm = RMSNorm(dim)

    def forward(self, x):
        for attn, ff in self.layers:
            x = attn(x) + x
            x = ff(x) + x
        return self.norm(x)


class PartialFTTransformer(nn.Module):
    """Attention and a feed-forward block across frequencies, then across time,
    on a (batch, channels, freqs, time) input."""

    def __init__(self, dim, dim_head, rotary_embed):
        super().__init__()
        heads = dim // dim_head
        self.attnF = Attention(dim, heads, dim_head, rotary_embed)
        self.ffF = FeedForward(dim)
        self.attnT = Attention(dim, heads, dim_head, rotary_embed)
        self.ffT = FeedForward(dim)

    def forward(self, x):
        b = len(x)
        x = rearrange(x, "b c f t -> (b t) f c")
        x = x + self.attnF(x)
        x = x + self.ffF(x)
        x = rearrange(x, "(b t) f c -> (b f) t c", b=b)
        x = x + self.attnT(x)
        x = x + self.ffT(x)
        return rearrange(x, "(b f) t c -> b c f t", b=b)


class SumHead(nn.Module):
    """Beat and downbeat logits; a downbeat counts as a beat too."""

    def __init__(self, dim):
        super().__init__()
        self.beat_downbeat_lin = nn.Linear(dim, 2)

    def forward(self, x):
        beat, downbeat = rearrange(self.beat_downbeat_lin(x), "b t c -> c b t", c=2)
        return beat.float() + downbeat.float(), downbeat.float()


def _stem(spect_dim, stem_dim):
    return nn.Sequential(
        OrderedDict(
            rearrange_tf=Rearrange("b t f -> b f t"),
            bn1d=nn.BatchNorm1d(spect_dim),
            add_channel=Rearrange("b f t -> b 1 f t"),
            conv2d=nn.Conv2d(
                1, stem_dim, (4, 3), stride=(4, 1), padding=(0, 1), bias=False
            ),
            bn2d=nn.BatchNorm2d(stem_dim),
            activation=nn.GELU(),
        )
    )


def _frontend_block(in_dim, out_dim, rotary_embed):
    return nn.Sequential(
        OrderedDict(
            partial=PartialFTTransformer(in_dim, HEAD_DIM, rotary_embed),
            conv2d=nn.Conv2d(
                in_dim, out_dim, (2, 3), stride=(2, 1), padding=(0, 1), bias=False
            ),
            norm=nn.BatchNorm2d(out_dim),
            activation=nn.GELU(),
        )
    )


class BeatThis(nn.Module):
    """Log-mel spectrogram frames (batch, time, 128) in, (beat, downbeat)
    logits per frame (batch, time) out."""

    def __init__(self):
        super().__init__()
        rotary_embed = RotaryEmbedding(HEAD_DIM)  # shared by every attention
        blocks, dim, freqs = [], STEM_DIM, SPECT_DIM // 4
        for _ in range(3):
            blocks.append(_frontend_block(dim, dim * 2, rotary_embed))
            dim, freqs = dim * 2, freqs // 2
        self.frontend = nn.Sequential(
            OrderedDict(
                stem=_stem(SPECT_DIM, STEM_DIM),
                blocks=nn.Sequential(*blocks),
                concat=Rearrange("b c f t -> b t (c f)"),
                linear=nn.Linear(dim * freqs, TRANSFORMER_DIM),
            )
        )
        self.transformer_blocks = Transformer(
            TRANSFORMER_DIM,
            N_LAYERS,
            TRANSFORMER_DIM // HEAD_DIM,
            HEAD_DIM,
            rotary_embed,
            FF_MULT,
        )
        self.task_heads = SumHead(TRANSFORMER_DIM)

    def forward(self, x):
        return self.task_heads(self.transformer_blocks(self.frontend(x)))
