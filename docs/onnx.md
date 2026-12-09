# Guitar isolation on ONNX

Code: `tabgen.py` (`separate`, `separate_segment`, `_spec`, `_ispec`, `fetch_model`) and
`tools/export_demucs.py`. Model: `%LOCALAPPDATA%\guitartab\models\htdemucs_6s.onnx` (115 MB;
`GUITARTAB_MODELS` moves it), downloaded by `python tabgen.py fetch-model` from the `models-1`
release and checked against `MODEL_SHA256`. The beat model goes the same way: [rhythm.md](rhythm.md).

## Why

demucs runs on PyTorch: about 300 MB for the CPU build, about 2.5 GB for CUDA, and the CUDA build
replaces whatever torch the rest of the machine uses. On CPU it took 96 s for a 3:16 song. The
same network on onnxruntime runs on any GPU through DirectML (Windows: NVIDIA, AMD, Intel), CUDA
or CoreML (macOS), needs no PyTorch at all, and is the only way small Windows/Mac/Linux binaries
are possible.

| 3:16 song, guitar stem | Time |
|---|---|
| demucs on PyTorch, CPU (v0.1.0) | 96 s |
| ONNX on onnxruntime, CPU | about 70 s (21 s per minute of audio) |
| ONNX on DirectML, RTX 5070 | **8.7 s** |
| Whole job in the app, import to tab, DirectML | 24 s (was 106 s) |

## What the graph contains

ONNX has no complex tensors and no inverse STFT, so the graph is HTDemucs with its spectrogram
steps cut off. `tools/export_demucs.py` exports `Core`, which takes the mixture `(1, 2, 343980)`
and its spectrogram as complex-as-channels `(1, 4, 2048, 336)` and returns the frequency
branch's spectrogram `(1, 6, 4, 2048, 336)` and the time branch's waveform `(1, 6, 2, 343980)`.
`tabgen.separate_segment` does the STFT before and the iSTFT after in numpy, then adds the two
branches, as `HTDemucs.forward` does.

The input is fixed at one 7.8 s segment, the model's training length: HTDemucs pads anything
shorter up to it, so dynamic shapes would buy nothing. `separate` cuts a song into segments with
25% overlap and cross-fades them with triangle weights; a short final segment takes real audio
from before it as context rather than zeros. That is the scheme demucs' own `apply_model(split=True)`
uses, written fresh in numpy.

The numpy STFT reproduces `torch.stft(..., normalized=True, center=True, pad_mode="reflect")` with
a periodic Hann window: within 5e-8 of torch on the same input. The iSTFT is overlap-add divided by
the summed squared window.

## Checks

Against demucs on PyTorch (`apply_model`, shifts=0), 60 s of a real song:

```
spec max err 4.77e-08 of 0.2235
ispec SDR 136.5 dB
60 s song, guitar SDR ONNX vs torch apply_model: 70.0 dB
```

70 dB SDR is identical for listening purposes; the rest is float rounding. DirectML against
onnxruntime's CPU provider on the same segment: 102 dB (spectrogram) and 79 dB (waveform).
`test_tabgen.py` checks the STFT round trip and that the model runs; the export check is a dev
step (it needs torch and demucs) and is repeated whenever the model is re-exported.

## Hard-won

**PyTorch's fused attention has no ONNX op.** In eval mode `nn.MultiheadAttention` takes a fast
path, `aten::_native_multi_head_attention`, and the export fails with
`UnsupportedOperatorError: Exporting the operator 'aten::_native_multi_head_attention' to ONNX
opset version 17 is not supported`. `torch.backends.mha.set_fastpath_enabled(False)` before
exporting gives the plain ops.

**DirectML multiplies the two outputs of a Split wrong.** The first export ran right on CPU and
came back garbage on DirectML (onnxruntime-directml 1.24.4, RTX 5070): the time branch's output was
up to 84,389 where it should be about 1.3, SDR against CPU -97 dB. It was not precision and not
graph fusion (still wrong with every ORT optimization off and with `disable_metacommands`).
Exposing intermediate outputs to find it moved the error around, because that changes how
DirectML partitions the graph. Cutting the graph into prefixes with `onnx.utils.extract_model`
and comparing each on CPU and DirectML found the first bad node: the `Mul` of
`Split -> (a, Sigmoid(b))`, which is how GLU exports. Its inputs matched to 1e-4 and its output
was 15x off. The exporter now replaces `F.glu` with two `narrow` slices, so the graph has no
Split; DirectML then matches CPU. If a future model misbehaves on one provider and not another,
start with the same prefix-cutting.

## Where the model comes from

`tools/export_demucs.py` needs PyTorch and demucs, so it runs on a dev machine, once per model
change. The file goes up as a release asset (`models-1`), never into git (large binaries stay out of
the repo). Re-exporting changes its SHA-256; bump the release tag and `MODEL_SHA256`
together. Without internet access, a machine gets the model by running the exporter, or by
copying the file into the models folder.

With no ONNX model but demucs and PyTorch installed, `isolate_guitar` still uses PyTorch.
