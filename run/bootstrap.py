#!/usr/bin/env python3
"""Dependency checks, explicit downloads and game discovery for tf2hu.

Every artifact lives under ``paths.THIRDPARTY`` (outside the repository).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from common import paths

LARGE_ARTIFACT_BYTES = 500 * 1024 * 1024


@dataclass(frozen=True)
class DeclaredArtifact:
    name: str
    rel_path: str  # relative to paths.THIRDPARTY
    expected_bytes: int | None = None
    expected_sha256: str | None = None
    url: str | None = None


# audiocpp_* and the CUDA 13 runtime libs are built/copied locally (audio.cpp v0.9.6 @ 04a37f2, CUDA 13.5, gcc 16.2);
# they have no download URL, so they are pinned by size + SHA-256 only.
DECLARED_ARTIFACTS: tuple[DeclaredArtifact, ...] = (
    DeclaredArtifact("drama3_gguf", "drama3-gguf/drama-3-backbone-8bit-F32-routers-BF16-embed-head-experts-Q4_K_S.gguf", 25_634_025_024, "415e20ee598f51409864517b8e8b5efd51e50c45583a37c8ffaa70952fa15bd5", "https://huggingface.co/Jmica/Drama-3-GGUF/resolve/060acc8e5d9e5d16baf647c775dfe1a1438f5f35/drama-3-backbone-8bit-F32-routers-BF16-embed-head-experts-Q4_K_S.gguf"),
    DeclaredArtifact("audiocpp_cli", "audio.cpp-drama3/app/audiocpp_cli", 129_374_536, expected_sha256="9b6db466d6e40b71e4797295c729e314768649254ca5311baed29514a9f18569"),
    DeclaredArtifact("audiocpp_server", "audio.cpp-drama3/app/audiocpp_server", 137_572_456, expected_sha256="2695ac84ecc6841980ff73f1c0fb3a256ced6112db52851bb9773ca361533c41"),
    DeclaredArtifact("fish_drama3_spec", "audio.cpp-drama3/model_specs/fish_drama3.json", expected_sha256="308bdc1018db79db6d692822a660d4409ac288251a370f20894badebe47c6889"),
    DeclaredArtifact("libcudart", "audio.cpp-bin/runtime/libcudart.so.13", 806_720, "be114eaabb3f3251cf30b6e334be5e8c3cf1b12c0a11c17295a810dd83cc141a"),
    DeclaredArtifact("libcublas", "audio.cpp-bin/runtime/libcublas.so.13", 57_282_152, "b43f57b2185afdc10537b8422177edc7c1436f98cced0d2dc216b5acf9eeb00c"),
    DeclaredArtifact("libcublasLt", "audio.cpp-bin/runtime/libcublasLt.so.13", 551_653_208, "34e7a85fe998f33cff4e66968eb32b86ae973e10a66fc62e9ddb58d37763a1ff"),
    DeclaredArtifact("libcufft", "audio.cpp-bin/runtime/libcufft.so.12", 236_202_016, "0aa64e52a7910b913652f027a06f976cf21285b43e5dbd156ef75799f41d154d"),
    DeclaredArtifact("voice_isolator_denoiser", "voice-isolator/denoiser.safetensors", 256_260_128, "647335a6aeb4dc706b895532c209d51e0e84a4849d17b339f00d4392a050ae53", "https://huggingface.co/inworld/voice-isolator/resolve/9b0285b3fe8403aa8e2f1dbb2165a80a4294c970/denoiser.safetensors"),
    DeclaredArtifact("project_venv_python", "venv/bin/python"),
    DeclaredArtifact("rvc_venv_python", "rvc_env/bin/python"),
    DeclaredArtifact("rvc_infer_cli", "rvc/infer/cli.py"),
    DeclaredArtifact("rvc_train_script", "rvc/train/train.py"),
    DeclaredArtifact("rvc_pretrained_g48k", "rvc/assets/pretrained_v2/f0G48k.pth", 75_465_569, "b5d51f589cc3632d4eae36a315b4179397695042edc01d15312e1bddc2b764a4", "https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/main/pretrained_v2/f0G48k.pth"),
    DeclaredArtifact("rvc_pretrained_d48k", "rvc/assets/pretrained_v2/f0D48k.pth", 142_875_703, "2269b73c7a4cf34da09aea99274dabf99b2ddb8a42cbfb065fb3c0aa9a2fc748", "https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/main/pretrained_v2/f0D48k.pth"),
    DeclaredArtifact("rvc_rmvpe", "rvc/assets/rmvpe/rmvpe.pt", 181_184_272, "6d62215f4306e3ca278246188607209f09af3dc77ed4232efdd069798c4ec193", "https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/main/rmvpe.pt"),
    DeclaredArtifact("whisper_large_v3", "whisper-large-v3/model.safetensors", 3_087_130_976, "a8e94b85976e5864ba3e9525c7e6c83b2a1eca42d4b797a0c7c24d778e40fd95", "https://huggingface.co/openai/whisper-large-v3/resolve/main/model.safetensors"),
    # III.9 Hungarian fallback TTS (run/alt_tts_env.py): F5-TTS Hungarian fine-tune
    # (Maxdorger29/f5-tts-hungarian, CC-BY-NC-4.0, F5-TTS v1 Base) + its vocos vocoder
    # (charactr/vocos-mel-24khz). Pinned by SHA-256, not by HF revision.
    DeclaredArtifact("f5_tts_hungarian_checkpoint", "f5-tts-hungarian/model_last_final.safetensors", 671_699_880, "e0faed30c66650c5b321d6dccdbd0b53e672ba65cf16afa681e66dda95b22b1c", "https://huggingface.co/Maxdorger29/f5-tts-hungarian/resolve/main/model_last_final.safetensors"),
    DeclaredArtifact("f5_tts_hungarian_vocab", "f5-tts-hungarian/vocab.txt", 228, "6d234b4abf247e977fb98521052fcb569a065447aa0ec312d6642878b8d316ac", "https://huggingface.co/Maxdorger29/f5-tts-hungarian/resolve/main/vocab.txt"),
    DeclaredArtifact("f5_tts_hungarian_config", "f5-tts-hungarian/config.json", 1_374, "13cb7afbff3890b48e48d17dcd6afa68301937daf367c5eb4b053f2b29e85c69", "https://huggingface.co/Maxdorger29/f5-tts-hungarian/resolve/main/config.json"),
    DeclaredArtifact("f5_vocos_config", "vocos-mel-24khz/config.yaml", 461, "da9033922f969a47f0c160010226919e59f27761fd5066f3828d46de6650b0fc", "https://huggingface.co/charactr/vocos-mel-24khz/resolve/main/config.yaml"),
    DeclaredArtifact("f5_vocos_weights", "vocos-mel-24khz/pytorch_model.bin", 54_365_991, "97ec976ad1fd67a33ab2682d29c0ac7df85234fae875aefcc5fb215681a91b2a", "https://huggingface.co/charactr/vocos-mel-24khz/resolve/main/pytorch_model.bin"),
    DeclaredArtifact("alt_tts_venv_python", "alt_tts_env/bin/python"),
    # Whisper large-v3 (generic gate), its Hungarian fine-tune (pron_check second ASR) and the Piper Hungarian voices
    # (native reference clips for F5); hash-pinned, `python -m run.bootstrap --download` fetches whatever is missing.
    DeclaredArtifact("wlv3_added_tokens_json", "whisper-large-v3/added_tokens.json", 34_648, "3c51f66c4c21f9e126970078f11ae77a78c74aee8df606ee9daba86e467108e0", "https://huggingface.co/openai/whisper-large-v3/resolve/main/added_tokens.json"),
    DeclaredArtifact("wlv3_config_json", "whisper-large-v3/config.json", 1_272, "ad0e8d1e46f4d01f7861a21509e5d0f977d6cc1f367a370603c92541d819807b", "https://huggingface.co/openai/whisper-large-v3/resolve/main/config.json"),
    DeclaredArtifact("wlv3_generation_config_json", "whisper-large-v3/generation_config.json", 3_903, "fbdfa70135de9b1d31553393f14e80aaeb1936ea36576b2ba864055943c09d23", "https://huggingface.co/openai/whisper-large-v3/resolve/main/generation_config.json"),
    DeclaredArtifact("wlv3_merges_txt", "whisper-large-v3/merges.txt", 493_869, "2df2990a395e35e8dfbc7511e08c12d56018d8d04691e0133e5d63b21e154dc6", "https://huggingface.co/openai/whisper-large-v3/resolve/main/merges.txt"),
    DeclaredArtifact("wlv3_normalizer_json", "whisper-large-v3/normalizer.json", 52_666, "bf1c507dc8724ca9cf9903640dacfb69dae2f00edee4f21ceba106a7392f26dd", "https://huggingface.co/openai/whisper-large-v3/resolve/main/normalizer.json"),
    DeclaredArtifact("wlv3_preprocessor_config_json", "whisper-large-v3/preprocessor_config.json", 340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711", "https://huggingface.co/openai/whisper-large-v3/resolve/main/preprocessor_config.json"),
    DeclaredArtifact("wlv3_special_tokens_map_json", "whisper-large-v3/special_tokens_map.json", 2_072, "1c70773c078cb2ca96e0fcff113102f1d3e2b1504272c3bb63b035d4a6700d87", "https://huggingface.co/openai/whisper-large-v3/resolve/main/special_tokens_map.json"),
    DeclaredArtifact("wlv3_tokenizer_json", "whisper-large-v3/tokenizer.json", 2_480_617, "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca", "https://huggingface.co/openai/whisper-large-v3/resolve/main/tokenizer.json"),
    DeclaredArtifact("wlv3_tokenizer_config_json", "whisper-large-v3/tokenizer_config.json", 282_843, "844b642c73a91359722f47b35705f7174686df33d252695d8572cf9ac03a6389", "https://huggingface.co/openai/whisper-large-v3/resolve/main/tokenizer_config.json"),
    DeclaredArtifact("wlv3_vocab_json", "whisper-large-v3/vocab.json", 1_036_558, "e2aa043ef015641d363d8288e7c241c85e36a5c761fb303598e0710233344387", "https://huggingface.co/openai/whisper-large-v3/resolve/main/vocab.json"),
    DeclaredArtifact("emotion_model", "audeering-emotion/model.safetensors", 661_375_508, "efa5ac1a13b2d2f42182738e44794b1eb4c0cdd221a8b4ae11304c3a5f5fae95", "https://huggingface.co/audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim/resolve/6eba34a2485ea31cb03600241787c3a5edab8626/model.safetensors"),
    DeclaredArtifact("emotion_config", "audeering-emotion/config.json", 2_344, "c0962c3d1f065972bbebbba0bbffb8016ef4e9aae4a9b07e5fec22f770d2cddb", "https://huggingface.co/audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim/resolve/6eba34a2485ea31cb03600241787c3a5edab8626/config.json"),
    DeclaredArtifact("emotion_preprocessor", "audeering-emotion/preprocessor_config.json", 214, "60ca5a31e13f69ee2fbf147504c8676db5f6398fd7a6b12294341dff838edfcf", "https://huggingface.co/audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim/resolve/6eba34a2485ea31cb03600241787c3a5edab8626/preprocessor_config.json"),
    DeclaredArtifact("wlv3hu_added_tokens_json", "whisper-large-v3-hu/added_tokens.json", 34_648, "3c51f66c4c21f9e126970078f11ae77a78c74aee8df606ee9daba86e467108e0", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/added_tokens.json"),
    DeclaredArtifact("wlv3hu_config_json", "whisper-large-v3-hu/config.json", 1_267, "3e5084f3b01be0e5c9b7b8f4480381a0c1578440c6e5679d8cdbd4015a69fc23", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/config.json"),
    DeclaredArtifact("wlv3hu_generation_config_json", "whisper-large-v3-hu/generation_config.json", 3_852, "85b72b50991fe079b3acba1823fc872fde61f6e036467f026edef4faf2672377", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/generation_config.json"),
    DeclaredArtifact("wlv3hu_merges_txt", "whisper-large-v3-hu/merges.txt", 493_869, "2df2990a395e35e8dfbc7511e08c12d56018d8d04691e0133e5d63b21e154dc6", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/merges.txt"),
    DeclaredArtifact("wlv3hu_model_00001_of_00002_safetensors", "whisper-large-v3-hu/model-00001-of-00002.safetensors", 4_993_448_880, "8f24ab3108978c2b35f59a162f2cf9431be4506b24180caa37ab025fa7ea70d2", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/model-00001-of-00002.safetensors"),
    DeclaredArtifact("wlv3hu_model_00002_of_00002_safetensors", "whisper-large-v3-hu/model-00002-of-00002.safetensors", 1_180_663_192, "33feddadea793a2072e38f0f4965d6b156326ad904d958f61e6a2cb059b82ca7", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/model-00002-of-00002.safetensors"),
    DeclaredArtifact("wlv3hu_model_safetensors_index_json", "whisper-large-v3-hu/model.safetensors.index.json", 111_598, "42cd1e689ab096987f668b944b9440547114e00ecfe49304e3bc70167234d5b3", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/model.safetensors.index.json"),
    DeclaredArtifact("wlv3hu_normalizer_json", "whisper-large-v3-hu/normalizer.json", 52_666, "bf1c507dc8724ca9cf9903640dacfb69dae2f00edee4f21ceba106a7392f26dd", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/normalizer.json"),
    DeclaredArtifact("wlv3hu_preprocessor_config_json", "whisper-large-v3-hu/preprocessor_config.json", 340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/preprocessor_config.json"),
    DeclaredArtifact("wlv3hu_special_tokens_map_json", "whisper-large-v3-hu/special_tokens_map.json", 2_072, "1c70773c078cb2ca96e0fcff113102f1d3e2b1504272c3bb63b035d4a6700d87", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/special_tokens_map.json"),
    DeclaredArtifact("wlv3hu_tokenizer_json", "whisper-large-v3-hu/tokenizer.json", 2_480_617, "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/tokenizer.json"),
    DeclaredArtifact("wlv3hu_tokenizer_config_json", "whisper-large-v3-hu/tokenizer_config.json", 282_843, "844b642c73a91359722f47b35705f7174686df33d252695d8572cf9ac03a6389", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/tokenizer_config.json"),
    DeclaredArtifact("wlv3hu_vocab_json", "whisper-large-v3-hu/vocab.json", 1_036_558, "e2aa043ef015641d363d8288e7c241c85e36a5c761fb303598e0710233344387", "https://huggingface.co/Trendency/whisper-large-v3-hu/resolve/main/vocab.json"),
    DeclaredArtifact("piper_hu_hu_imre_medium_onnx", "piper-voices/hu_HU-imre-medium.onnx", 63_221_984, "bcec8e6e5404baca0fcaf2895da4d02d414d3340b9f80bd94a2112b5c67061ae", "https://huggingface.co/rhasspy/piper-voices/resolve/main/hu/hu_HU/imre/medium/hu_HU-imre-medium.onnx"),
    DeclaredArtifact("piper_hu_hu_imre_medium_onnx_json", "piper-voices/hu_HU-imre-medium.onnx.json", 6_106, "76255f7f3e37ef4f8c10a3685ba1b6727647a002e902fcafa2a0e2ee233a05f1", "https://huggingface.co/rhasspy/piper-voices/resolve/main/hu/hu_HU/imre/medium/hu_HU-imre-medium.onnx.json"),
    DeclaredArtifact("piper_hu_hu_berta_medium_onnx", "piper-voices/hu_HU-berta-medium.onnx", 63_221_984, "dfab34c778ca19b3c8aa9a87dc1f542def96810419920f51330567093068478b", "https://huggingface.co/rhasspy/piper-voices/resolve/main/hu/hu_HU/berta/medium/hu_HU-berta-medium.onnx"),
    DeclaredArtifact("piper_hu_hu_berta_medium_onnx_json", "piper-voices/hu_HU-berta-medium.onnx.json", 6_109, "82683edde9a71a9779660bfa5b06e277236d8c196dc75141d363a00c8aac8efa", "https://huggingface.co/rhasspy/piper-voices/resolve/main/hu/hu_HU/berta/medium/hu_HU-berta-medium.onnx.json"),
    # Second Hungarian ASR opinion next to the Whisper gate (run/asr_alt.py): BuzzASR/hungarian, a
    # Whisper-large-v3 fine-tune (MIT). Pinned to the HF repo revision 4c7e9c3 (2026-09-22).
    DeclaredArtifact("buzzasr_hungarian_model", "buzzasr-hungarian/model.safetensors", 3_087_130_976, "ceb63df7a78f6c4ef0596db282d966d9ae5bdee285843f8dd1493b5c3926db03", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/model.safetensors"),
    DeclaredArtifact("buzzasr_hungarian_config_json", "buzzasr-hungarian/config.json", 1_196, "543c0c07b0f90841c6a26f0628aab2643c5dad8be99fc1e9dbfd3b0cf21faf30", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/config.json"),
    DeclaredArtifact("buzzasr_hungarian_generation_config_json", "buzzasr-hungarian/generation_config.json", 3_942, "8f5ad7764ea2d206c3dce614d9956abc27608c8e3fa1ad09e2eff9f2aa916ef1", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/generation_config.json"),
    DeclaredArtifact("buzzasr_hungarian_preprocessor_config_json", "buzzasr-hungarian/preprocessor_config.json", 357, "654cf18d3e163b948ceaf9766da56ce0b52de265d58673cf61c9376f126bd499", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/preprocessor_config.json"),
    DeclaredArtifact("buzzasr_hungarian_added_tokens_json", "buzzasr-hungarian/added_tokens.json", 34_648, "3c51f66c4c21f9e126970078f11ae77a78c74aee8df606ee9daba86e467108e0", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/added_tokens.json"),
    DeclaredArtifact("buzzasr_hungarian_merges_txt", "buzzasr-hungarian/merges.txt", 493_869, "2df2990a395e35e8dfbc7511e08c12d56018d8d04691e0133e5d63b21e154dc6", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/merges.txt"),
    DeclaredArtifact("buzzasr_hungarian_normalizer_json", "buzzasr-hungarian/normalizer.json", 52_666, "bf1c507dc8724ca9cf9903640dacfb69dae2f00edee4f21ceba106a7392f26dd", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/normalizer.json"),
    DeclaredArtifact("buzzasr_hungarian_special_tokens_map_json", "buzzasr-hungarian/special_tokens_map.json", 2_186, "baea4ea09372eb4fca86b4e4346139fd73cb807d5087e9de0948e971739c3e74", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/special_tokens_map.json"),
    DeclaredArtifact("buzzasr_hungarian_tokenizer_json", "buzzasr-hungarian/tokenizer.json", 3_930_645, "5c1bf30c9e716e1477bedef846b01be0013daecb89e9e3ef7ab89b23c178df1b", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/tokenizer.json"),
    DeclaredArtifact("buzzasr_hungarian_tokenizer_config_json", "buzzasr-hungarian/tokenizer_config.json", 282_873, "3c75940dfce3a294fca7041a5faff011677f1b68fa85e47511bb8cf6dccaded6", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/tokenizer_config.json"),
    DeclaredArtifact("buzzasr_hungarian_vocab_json", "buzzasr-hungarian/vocab.json", 835_528, "6788c80b082e9b0d1393147d3a3e62ba19285ac0c82ace8e5ef00f37ead58971", "https://huggingface.co/BuzzASR/hungarian/resolve/4c7e9c3aeb59fb7c55711d410ff118942e9d6d50/vocab.json"),
    # IV.3 speaker-similarity gate (run/gate_env.py, pinned HF revision 0f99f2d0).
    DeclaredArtifact("speaker_sim_ecapa", "speechbrain/spkrec-ecapa-voxceleb/embedding_model.ckpt", 83_316_686, "0575cb64845e6b9a10db9bcb74d5ac32b326b8dc90352671d345e2ee3d0126a2", "https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb/resolve/0f99f2d0ebe89ac095bcc5903c4dd8f72b367286/embedding_model.ckpt"),
    # ReDimNet2+ comparison (pipeline/speaker_embed_redimnet.py; code vendored from
    # lab260ru/redimnet2-plus @2a8d6dbd, MIT; weights Apache-2.0, pinned HF revision fd45d196).
    DeclaredArtifact("speaker_sim_redimnet2", "redimnet2-plus/pytorch_model_fsdp.bin", 100_531_990, "57056ea3ff1afcf6d825f0f44abc0a4c68fcdd6738ec36e23017df060712f02b", "https://huggingface.co/lab260/redimnet2-plus/resolve/fd45d1968c0ea91b62ad0d2469eee4607756bb07/pytorch_model_fsdp.bin"),
    # UTMOSv2 MOS predictor (run/mos_utmos.py), MIT; fold 0 weights pinned by HF revision + LFS sha256.
    DeclaredArtifact("mos_utmosv2_fold0", "utmosv2/fold0_s42_best_model.pth", 818_531_314, "c8149d988e4bbf3f347e6966b5d769de347a5f8c59ffca1dc4bd4bf5b8585e57", "https://huggingface.co/sarulab-speech/UTMOSv2/resolve/506474f2b33dc77c234d668cc419be1861899cad/fold0_s42_best_model.pth"),
)


def _with_local_pins(artifacts: tuple[DeclaredArtifact, ...]) -> tuple[DeclaredArtifact, ...]:
    """Locally built audio.cpp artifacts: ``thirdparty/audio.cpp-drama3/pins.json`` (written by
    ``run/build_audiocpp.sh``) overrides the built-in size/SHA-256 of the development build."""
    from run import audiocpp_pins
    pins = audiocpp_pins.load()
    if not pins:
        return artifacts
    out = []
    for artifact in artifacts:
        pin = pins.get(artifact.name)
        out.append(DeclaredArtifact(artifact.name, artifact.rel_path, pin["bytes"], pin["sha256"], artifact.url)
                   if pin else artifact)
    return tuple(out)


DECLARED_ARTIFACTS = _with_local_pins(DECLARED_ARTIFACTS)

def _target(artifact: DeclaredArtifact, root: str | Path) -> Path:
    rel = Path(artifact.rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"artifact {artifact.name} must be relative to the thirdparty root: {artifact.rel_path}")
    return Path(root) / rel


def _sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches(path: Path, artifact: DeclaredArtifact, *, check_large_hashes: bool = False) -> tuple[bool, list[str]]:
    problems: list[str] = []
    size = path.stat().st_size
    if artifact.expected_bytes is not None and size != artifact.expected_bytes:
        problems.append(f"size mismatch: expected {artifact.expected_bytes}, got {size}")
    if artifact.expected_sha256 and (size < LARGE_ARTIFACT_BYTES or check_large_hashes):
        actual = _sha256(path)
        if actual.lower() != artifact.expected_sha256.lower():
            problems.append(f"SHA-256 mismatch: expected {artifact.expected_sha256}, got {actual}")
    return not problems, problems


def verify_artifacts(artifacts: tuple[DeclaredArtifact, ...] = DECLARED_ARTIFACTS, *,
                     root: str | Path = paths.THIRDPARTY, check_large_hashes: bool = False) -> dict:
    verified: list[str] = []
    missing: list[str] = []
    mismatched: list[dict] = []
    problems: list[str] = []
    for artifact in artifacts:
        target = _target(artifact, root)
        if not target.is_file():
            missing.append(artifact.name)
            problems.append(f"missing artifact {artifact.name} ({artifact.rel_path})")
            continue
        matches, failures = _matches(target, artifact, check_large_hashes=check_large_hashes)
        if matches:
            verified.append(artifact.name)
        else:
            mismatched.append({"name": artifact.name, "rel_path": artifact.rel_path,
                               "problems": failures})
            problems.extend(f"{artifact.name}: {problem}" for problem in failures)
    return {"ok": not problems, "verified": verified, "missing": missing,
            "mismatched": mismatched, "problems": problems}


def download_artifact(artifact: DeclaredArtifact, *, root: str | Path = paths.THIRDPARTY,
                      offline: bool = True, chunk_size: int = 1024 * 1024,
                      opener=None) -> Path:
    target = _target(artifact, root)
    if target.is_file():
        matches, _ = _matches(target, artifact, check_large_hashes=True)
        if matches:
            return target
    if offline:
        raise RuntimeError(f"offline mode: refusing to download missing artifact {artifact.name} ({artifact.rel_path})")
    if not artifact.url:
        raise ValueError(f"artifact {artifact.name} has no download URL")
    target.parent.mkdir(parents=True, exist_ok=True)
    part_path = target.with_name(target.name + ".part")
    offset = part_path.stat().st_size if part_path.is_file() else 0
    headers = {"Range": f"bytes={offset}-"} if offset > 0 else {}
    request = urllib.request.Request(artifact.url, headers=headers)
    open_url = opener or urllib.request.urlopen
    response = open_url(request)
    try:
        status = response.getcode() if hasattr(response, "getcode") else getattr(response, "status", 200)
        append = offset > 0 and status == 206
        with part_path.open("ab" if append else "wb") as destination:
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                destination.write(chunk)
            destination.flush()
            os.fsync(destination.fileno())
    finally:
        close = getattr(response, "close", None)
        if close:
            close()
    matches, failures = _matches(part_path, artifact, check_large_hashes=True)
    if not matches:
        raise ValueError(f"download verification failed for {artifact.name}: {'; '.join(failures)}")
    os.replace(part_path, target)
    return target


def discover_game_installation() -> dict:
    """Locate and validate Team Fortress 2 through the Steam library metadata."""
    root = paths.game_root()
    return {"game_root": str(root), "vo_vpk": str(root / paths.VO_VPK),
            "vpk_count": len(list((root / "tf").glob("*.vpk")))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check declared dependencies (default)")
    parser.add_argument("--download", action="store_true", help="download missing declared artifacts")
    parser.add_argument("--discover-game", action="store_true", help="discover and validate TF2")
    parser.add_argument("--init", action="store_true", help="create the data directory layout")
    parser.add_argument("--json", action="store_true", help="emit compact JSON")
    args = parser.parse_args(argv)
    result: dict = {}
    try:
        if args.init:
            paths.ensure_dirs()
            result["data"] = str(paths.DATA)
        if args.download:
            outcomes = []
            for artifact in DECLARED_ARTIFACTS:
                try:
                    path = download_artifact(artifact, offline=False)
                    outcomes.append({"name": artifact.name, "path": str(path), "ok": True})
                except Exception as exc:  # surfaced per artifact to support resumable retries
                    outcomes.append({"name": artifact.name, "ok": False, "error": str(exc)})
            result["downloads"] = outcomes
            result["ok"] = all(item["ok"] for item in outcomes)
        elif not args.init or args.check:
            result.update(verify_artifacts())
        if args.discover_game:
            result["game"] = discover_game_installation()
        print(json.dumps(result, sort_keys=True) if args.json else json.dumps(result, indent=2, sort_keys=True))
        return 0 if result.get("ok", True) else 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True) if args.json else str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
