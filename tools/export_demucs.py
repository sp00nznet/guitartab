"""Export demucs htdemucs_6s to ONNX, without its STFT/iSTFT (those run in numpy, tabgen.Separator).

  py tools/export_demucs.py [out.onnx]      needs torch + demucs (dev machine only, not users)

ONNX has no complex tensors and no iSTFT, so the graph takes the mixture and its spectrogram as
complex-as-channels and returns the frequency branch's spectrogram and the time branch's waveform;
tabgen adds them after its own iSTFT. Input is one fixed 7.8 s segment (the model's training
length): the model only works at that length anyway, and fixed shapes export cleanly.

`Core.forward` follows the middle of demucs' HTDemucs.forward (demucs/htdemucs.py, MIT, Meta
Platforms): see NOTICE. docs/onnx.md has the why and the numbers.
"""
import sys
from pathlib import Path

import torch
from demucs.pretrained import get_model
from einops import rearrange

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "AppData/Local/guitartab/models/htdemucs_6s.onnx"


def glu_by_slices(x, dim=-1):
    """F.glu without a Split node. ONNX exports glu as Split -> Sigmoid -> Mul, and DirectML
    (onnxruntime-directml 1.24.4, RTX 5070) multiplies the two Split outputs wrong: the model's
    output came back 15x off. Two Slices compute the same thing and run right. docs/onnx.md."""
    half = x.shape[dim] // 2
    return x.narrow(dim, 0, half) * torch.sigmoid(x.narrow(dim, half, half))


class Core(torch.nn.Module):
    """HTDemucs between _spec and _ispec. mix (1, 2, L), mag (1, 4, 2048, T) -> spec out, wave out."""

    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, mix, mag):
        m = self.m
        x = mag
        B, C, Fq, T = x.shape
        mean = x.mean(dim=(1, 2, 3), keepdim=True)
        std = x.std(dim=(1, 2, 3), keepdim=True)
        x = (x - mean) / (1e-5 + std)
        xt = mix
        meant = xt.mean(dim=(1, 2), keepdim=True)
        stdt = xt.std(dim=(1, 2), keepdim=True)
        xt = (xt - meant) / (1e-5 + stdt)

        saved, saved_t, lengths, lengths_t = [], [], [], []
        for idx, encode in enumerate(m.encoder):
            lengths.append(x.shape[-1])
            inject = None
            if idx < len(m.tencoder):
                lengths_t.append(xt.shape[-1])
                tenc = m.tencoder[idx]
                xt = tenc(xt)
                if not tenc.empty:
                    saved_t.append(xt)
                else:
                    inject = xt
            x = encode(x, inject)
            if idx == 0 and m.freq_emb is not None:
                frs = torch.arange(x.shape[-2], device=x.device)
                emb = m.freq_emb(frs).t()[None, :, :, None].expand_as(x)
                x = x + m.freq_emb_scale * emb
            saved.append(x)
        if m.crosstransformer:
            if m.bottom_channels:
                b, c, f, t = x.shape
                x = rearrange(x, "b c f t-> b c (f t)")
                x = m.channel_upsampler(x)
                x = rearrange(x, "b c (f t)-> b c f t", f=f)
                xt = m.channel_upsampler_t(xt)
            x, xt = m.crosstransformer(x, xt)
            if m.bottom_channels:
                x = rearrange(x, "b c f t-> b c (f t)")
                x = m.channel_downsampler(x)
                x = rearrange(x, "b c (f t)-> b c f t", f=f)
                xt = m.channel_downsampler_t(xt)
        for idx, decode in enumerate(m.decoder):
            skip = saved.pop(-1)
            x, pre = decode(x, skip, lengths.pop(-1))
            offset = m.depth - len(m.tdecoder)
            if idx >= offset:
                tdec = m.tdecoder[idx - offset]
                length_t = lengths_t.pop(-1)
                if tdec.empty:
                    pre = pre[:, :, 0]
                    xt, _ = tdec(pre, None, length_t)
                else:
                    skip = saved_t.pop(-1)
                    xt, _ = tdec(xt, skip, length_t)
        S = len(m.sources)
        x = x.view(B, S, -1, Fq, T) * std[:, None] + mean[:, None]
        xt = xt.view(B, S, -1, mix.shape[-1]) * stdt[:, None] + meant[:, None]
        return x, xt


def main():
    bag = get_model("htdemucs_6s")
    m = bag.models[0].eval()  # htdemucs_6s is a bag of one
    length = int(m.segment * m.samplerate)
    frames = -(-length // m.hop_length)
    mix = torch.randn(1, 2, length)
    mag = torch.randn(1, 4, m.nfft // 2, frames)
    torch.backends.mha.set_fastpath_enabled(False)  # the fused attention kernel has no ONNX op
    torch.nn.functional.glu = glu_by_slices  # demucs calls F.glu and nn.GLU, both look it up here
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with torch.no_grad():
        torch.onnx.export(Core(m), (mix, mag), str(OUT), input_names=["mix", "mag"],
                          output_names=["spec", "wave"], opset_version=17, dynamo=False)
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.0f} MB): segment {length} samples, {frames} frames, "
          f"sources {m.sources}, nfft {m.nfft}, hop {m.hop_length}")


if __name__ == "__main__":
    main()
