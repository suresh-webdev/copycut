# Mac AI Director · private test build

This is an optional third Auto Edit mode. Simple and Cinematic still run
entirely on the phone. No billing or online music service is involved.

## Test on the prepared Mac

1. Double-click [Start-Director.command](tools/Start-Director.command) and
   wait for the ready message. Keep the Mac awake on the same trusted Wi-Fi
   as the phone. The server runs for four hours. Ctrl-C stops it earlier.
   The optional [asset server](WIFI_TEST.md) is separate.
2. Install the paired debug APK. In **Create a Reel → Auto Edit**, choose
   media, review the selection, then tap **Next · Music & style**.
3. Pick your own music file or video with audio or keep the edit silent. Choose **Mac AI Director**
   and export. A connection or inference error stops this mode. Choose
   **Cinematic** for a fully local retry.
4. Review the resulting shot order, trim points and pacing in the editor.
   For a fair comparison, try the same clips and music in Cinematic.

## What crosses the network

Only Mac mode sends samples. Each video contributes 2–12 small JPEG frames,
each photo contributes one, and the music contributes an accent count.
The request omits file names, original files, GPS metadata and audio.
Frames are visual content and may identify people. Only use media you
have permission to share with the Mac. The handler processes images in
memory and passes a contact sheet to a loopback-only Ollama instance.

The phone uses the test certificate from the Wi-Fi installer for HTTPS on
port 18747. A bearer token is bundled in the private debug APK. Anyone with
that APK on the LAN can use the service. Do not share it publicly or expose
the port to the internet. This is not a production authentication scheme.

## Inference

- [Lighthouse](https://github.com/line/lighthouse/tree/9b04316efe436d0cd4082e565e22b75f5f8bdb98)
  supplies QD-DETR with the QVHighlights CLIP checkpoint. The Mac uses
  [CLIP ViT-B/32](https://huggingface.co/openai/clip-vit-base-patch32)
  to encode sampled frames and a fixed highlight query. It selects the
  highest-saliency sample per video. Sparse sampling can miss brief action.
- [Qwen3-VL 2B](https://ollama.com/library/qwen3-vl:2b) receives the numbered
  contact sheet and returns shot order and relative pacing. The service
  repairs duplicate or missing indices. Android validates the response,
  combines pacing with template statistics and music accents, enforces
  source bounds, then renders the editable project locally.
- These are pretrained models. No model is trained on the user's media.
  Verify checkpoint and dependency terms before commercial deployment.

## Local dependencies

The launcher expects Ollama, the repository Python environment with PyTorch,
Transformers, NumPy and Pillow, and local files under `build/director/`:

- `lighthouse-main/lighthouse/` at the revision above and SciPy under
  `deps/` or in the Python environment.
- `qd.ckpt` from Lighthouse's `results/qd_detr/qvhighlight/clip/best.ckpt`
  (SHA-256 `42798d352dde089a835cb4995eb9c8084a2e97337166abbbb09c12856aec2c55`).
- CLIP's `config.json`, `merges.txt`, `vocab.json`, `tokenizer_config.json`
  and `pytorch_model.bin` renamed to `clip.bin`
  (SHA-256 `a63082132ba4f97a80bea76823f544493bffa8082296d62d71581a4feff1576f`).

The Mac already has these files and the Ollama model. For a new pairing,
prepare the [Wi-Fi catalog](WIFI_TEST.md), generate a new random 32-byte
hex token in `build/wifi/catalog/director.token`, and rebuild the Wi-Fi APK.
Rotating the token invalidates old pairings. Keep these files out of Git.

## Pacing experiment

From the repository root run `.venv/bin/python apps/android/tools/train_pacing.py`.
The script fits a small ridge regression on 20 templates and evaluates on
10 held-out templates. Mean absolute error in multiples of each edit’s mean
shot duration fell from 0.642 for uniform spacing to 0.606. This measures
timing only. The second output estimates the likelihood of overlapping layers.
The two-panel animation itself is hand-authored.

The final weights in `EditModel.kt` use all 30 templates plus seven local
Japan projects and one corrected Malaysia timeline under `build/japan-trip`.
Without those private files the script reports a smaller final fit.
The trips are in-sample demonstrations. Qwen and QD-DETR run with their
pretrained weights. Neither was fine-tuned in this experiment.
