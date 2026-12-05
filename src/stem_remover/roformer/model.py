"""The BS-RoFormer network (band-split RoPE transformer), inference only.

Vendored from openmirlab/bs-roformer-infer at commit
95c8de7b0b091d00f064d694bf916a21866c32f5 (MIT, Copyright (c) 2025 OpenMIRLab),
itself based on lucidrains/BS-RoFormer (MIT, Copyright (c) 2023 Phil Wang).
See THIRD_PARTY_NOTICES.md.

Trimmed to what BS-RoFormer SW uses: the standard trunk and MLP mask heads, the
full frequency range, no training loss. Module and attribute names are kept as
upstream on purpose: they are the checkpoint's state_dict keys, and loading
with strict=True fails if any of them changes.

How it works: the STFT of each chunk is split into frequency bands, each band
is projected to `dim` features, and `depth` layers alternate attention along
time and along frequency (axial attention). One mask head per stem turns the
features back into a complex mask that multiplies the STFT, and the ISTFT gives
each stem's audio.
"""

from functools import partial

import torch
import torch.nn.functional as F
from einops import pack, rearrange, unpack
from rotary_embedding_torch import RotaryEmbedding
from torch import nn
from torch.nn import Module, ModuleList

# The 62 bands of the paper over 1025 STFT bins: narrow at low frequencies.
DEFAULT_FREQS_PER_BANDS = (
    (2,) * 24 + (4,) * 12 + (12,) * 8 + (24,) * 8 + (48,) * 8 + (128, 129)
)  # fmt: skip


class RMSNorm(Module):
    def __init__(self, dim):
        super().__init__()
        self.scale = dim**0.5
        self.gamma = nn.Parameter(torch.ones(dim))

    def forward(self, x):
        return F.normalize(x, dim=-1) * self.scale * self.gamma


class FeedForward(Module):
    def __init__(self, dim, mult=4):
        super().__init__()
        dim_inner = int(dim * mult)
        # Indices are state_dict keys: the Dropout slots of the original stay.
        self.net = nn.Sequential(
            RMSNorm(dim),
            nn.Linear(dim, dim_inner),
            nn.GELU(),
            nn.Dropout(0.0),
            nn.Linear(dim_inner, dim),
            nn.Dropout(0.0),
        )

    def forward(self, x):
        return self.net(x)


class Attend(Module):
    """Scaled dot-product attention; PyTorch picks the fastest exact kernel."""

    def forward(self, q, k, v):
        return F.scaled_dot_product_attention(q, k, v)


class Attention(Module):
    def __init__(self, dim, heads=8, dim_head=64, rotary_embed=None):
        super().__init__()
        self.heads = heads
        dim_inner = heads * dim_head
        self.rotary_embed = rotary_embed
        self.attend = Attend()
        self.norm = RMSNorm(dim)
        self.to_qkv = nn.Linear(dim, dim_inner * 3, bias=False)
        self.to_gates = nn.Linear(dim, heads)
        self.to_out = nn.Sequential(
            nn.Linear(dim_inner, dim, bias=False), nn.Dropout(0.0)
        )

    def forward(self, x):
        x = self.norm(x)
        q, k, v = rearrange(
            self.to_qkv(x), "b n (qkv h d) -> qkv b h n d", qkv=3, h=self.heads
        )
        if self.rotary_embed is not None:
            q = self.rotary_embed.rotate_queries_or_keys(q)
            k = self.rotary_embed.rotate_queries_or_keys(k)
        out = self.attend(q, k, v)
        gates = self.to_gates(x)
        out = out * rearrange(gates, "b n h -> b h n 1").sigmoid()
        return self.to_out(rearrange(out, "b h n d -> b n (h d)"))


class Transformer(Module):
    def __init__(self, *, dim, depth, dim_head=64, heads=8, rotary_embed=None):
        super().__init__()
        self.layers = ModuleList(
            ModuleList(
                [
                    Attention(
                        dim=dim,
                        dim_head=dim_head,
                        heads=heads,
                        rotary_embed=rotary_embed,
                    ),
                    FeedForward(dim=dim),
                ]
            )
            for _ in range(depth)
        )
        # Upstream builds these with norm_output=False: no final norm here.
        self.norm = nn.Identity()

    def forward(self, x):
        for attn, ff in self.layers:
            x = x + attn(x)
            x = x + ff(x)
        return self.norm(x)


class BandSplit(Module):
    def __init__(self, dim, dim_inputs):
        super().__init__()
        self.dim_inputs = dim_inputs
        self.to_features = ModuleList(
            nn.Sequential(RMSNorm(dim_in), nn.Linear(dim_in, dim))
            for dim_in in dim_inputs
        )

    def forward(self, x):
        x = x.split(self.dim_inputs, dim=-1)
        return torch.stack(
            [
                to_feature(band)
                for band, to_feature in zip(x, self.to_features, strict=True)
            ],
            dim=-2,
        )


def MLP(dim_in, dim_out, dim_hidden=None, depth=1, activation=nn.Tanh):  # noqa: N802
    dim_hidden = dim_hidden if dim_hidden is not None else dim_in
    dims = (dim_in, *((dim_hidden,) * (depth - 1)), dim_out)
    net = []
    for ind, (layer_dim_in, layer_dim_out) in enumerate(
        zip(dims[:-1], dims[1:], strict=True)
    ):
        net.append(nn.Linear(layer_dim_in, layer_dim_out))
        if ind < len(dims) - 2:
            net.append(activation())
    return nn.Sequential(*net)


class MaskEstimator(Module):
    def __init__(self, dim, dim_inputs, depth, mlp_expansion_factor=4):
        super().__init__()
        self.dim_inputs = dim_inputs
        dim_hidden = dim * mlp_expansion_factor
        self.to_freqs = ModuleList(
            nn.Sequential(
                MLP(dim, dim_in * 2, dim_hidden=dim_hidden, depth=depth),
                nn.GLU(dim=-1),
            )
            for dim_in in dim_inputs
        )

    def forward(self, x):
        x = x.unbind(dim=-2)
        return torch.cat(
            [mlp(band) for band, mlp in zip(x, self.to_freqs, strict=True)], dim=-1
        )


class BSRoformer(Module):
    def __init__(
        self,
        dim,
        *,
        depth,
        stereo=False,
        num_stems=1,
        time_transformer_depth=2,
        freq_transformer_depth=2,
        freqs_per_bands=DEFAULT_FREQS_PER_BANDS,
        dim_head=64,
        heads=8,
        stft_n_fft=2048,
        stft_hop_length=512,
        stft_win_length=2048,
        stft_normalized=False,
        mask_estimator_depth=2,
        mlp_expansion_factor=4,
    ):
        super().__init__()
        self.stereo = stereo
        self.audio_channels = 2 if stereo else 1
        self.num_stems = num_stems

        transformer_kwargs = dict(dim=dim, heads=heads, dim_head=dim_head)
        # One rotary embedding per axis, shared by every layer (as upstream).
        time_rotary_embed = RotaryEmbedding(dim=dim_head)
        freq_rotary_embed = RotaryEmbedding(dim=dim_head)
        self.layers = ModuleList(
            ModuleList(
                [
                    Transformer(
                        depth=time_transformer_depth,
                        rotary_embed=time_rotary_embed,
                        **transformer_kwargs,
                    ),
                    Transformer(
                        depth=freq_transformer_depth,
                        rotary_embed=freq_rotary_embed,
                        **transformer_kwargs,
                    ),
                ]
            )
            for _ in range(depth)
        )
        self.final_norm = RMSNorm(dim)

        self.stft_kwargs = dict(
            n_fft=stft_n_fft,
            hop_length=stft_hop_length,
            win_length=stft_win_length,
            normalized=stft_normalized,
        )
        self.stft_window_fn = partial(torch.hann_window, stft_win_length)

        freqs = stft_n_fft // 2 + 1
        if sum(freqs_per_bands) != freqs:
            raise ValueError(
                f"the bands must add up to {freqs} STFT bins, not {sum(freqs_per_bands)}"
            )
        freqs_per_bands_with_complex = tuple(
            2 * f * self.audio_channels for f in freqs_per_bands
        )
        self.band_split = BandSplit(dim=dim, dim_inputs=freqs_per_bands_with_complex)
        self.mask_estimators = ModuleList(
            MaskEstimator(
                dim=dim,
                dim_inputs=freqs_per_bands_with_complex,
                depth=mask_estimator_depth,
                mlp_expansion_factor=mlp_expansion_factor,
            )
            for _ in range(num_stems)
        )

    def forward(self, raw_audio):
        """raw_audio (batch, channels, time) -> (batch, stems, channels, time).

        einops axes: b batch, f freq, t time, s audio channel, n stems,
        c complex (2), d features.
        """
        device = raw_audio.device
        if raw_audio.ndim == 2:
            raw_audio = rearrange(raw_audio, "b t -> b 1 t")
        if raw_audio.shape[1] != self.audio_channels:
            raise ValueError(
                f"expected {self.audio_channels} channels, got {raw_audio.shape[1]}"
            )

        raw_audio, packed_shape = pack([raw_audio], "* t")
        stft_window = self.stft_window_fn(device=device)
        stft_repr = torch.stft(
            raw_audio, **self.stft_kwargs, window=stft_window, return_complex=True
        )
        stft_repr = torch.view_as_real(stft_repr)
        stft_repr = unpack(stft_repr, packed_shape, "* f t c")[0]
        # Stereo channels merge into the frequency axis, frequency first.
        stft_repr = rearrange(stft_repr, "b s f t c -> b (f s) t c")

        x = rearrange(stft_repr, "b f t c -> b t (f c)")
        x = self.band_split(x)

        for time_transformer, freq_transformer in self.layers:
            x = rearrange(x, "b t f d -> b f t d")
            x, ps = pack([x], "* t d")
            x = time_transformer(x)
            (x,) = unpack(x, ps, "* t d")
            x = rearrange(x, "b f t d -> b t f d")
            x, ps = pack([x], "* f d")
            x = freq_transformer(x)
            (x,) = unpack(x, ps, "* f d")
        x = self.final_norm(x)

        mask = torch.stack([fn(x) for fn in self.mask_estimators], dim=1)
        mask = rearrange(mask, "b n t (f c) -> b n f t c", c=2)

        # Complex multiplication of the spectrogram by each stem's mask.
        stft_repr = rearrange(stft_repr, "b f t c -> b 1 f t c")
        stft_repr = torch.view_as_complex(stft_repr) * torch.view_as_complex(mask)

        stft_repr = rearrange(
            stft_repr, "b n (f s) t -> (b n s) f t", s=self.audio_channels
        )
        recon_audio = torch.istft(
            stft_repr, **self.stft_kwargs, window=stft_window, return_complex=False
        )
        return rearrange(
            recon_audio,
            "(b n s) t -> b n s t",
            s=self.audio_channels,
            n=self.num_stems,
        )
