"""Export the Beat This! beat and downbeat tracker to ONNX (tabgen runs it with onnxruntime).

  python tools/export_beat_this.py [small0|final0] [out.onnx]     needs torch + beat-this (dev only)

The graph takes the log-mel spectrogram (1, frames, 128) at 50 frames a second and returns beat
and downbeat logits (1, frames) each. tabgen computes the spectrogram in numpy (`logmel`) and
does the chunking and peak picking that beat_this.inference does. Beat This! (CPJKU, MIT code and
weights): see NOTICE. docs/rhythm.md has the why and the checks.
"""
import sys
from pathlib import Path

import torch
from beat_this.inference import load_model

NAME = sys.argv[1] if len(sys.argv) > 1 else "final0"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path.home() / f"AppData/Local/guitartab/models/beat_this_{NAME}.onnx"


class Logits(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, spect):
        out = self.m(spect)
        return out["beat"], out["downbeat"]


def main():
    m = load_model(NAME, "cpu")
    for mod in m.modules():  # rotary embeddings cache frequencies per length; a trace would freeze one
        if hasattr(mod, "cache_if_possible"):
            mod.cache_if_possible = False
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with torch.no_grad():
        torch.onnx.export(Logits(m), (torch.randn(1, 1500, 128),), str(OUT), input_names=["spect"],
                          output_names=["beat", "downbeat"], opset_version=17, dynamo=False,
                          dynamic_axes={"spect": {1: "frames"}, "beat": {1: "frames"}, "downbeat": {1: "frames"}})
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
