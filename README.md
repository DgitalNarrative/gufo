# Gufo on Ryzen AI Strix Halo

This repository is a published working copy of [gufo-org/gufo](https://github.com/gufo-org/gufo).
It records how DeepSeek-V4.1-Flash-1214 `UD-Q2_K_XL` was brought up and
measured on a **Ryzen AI Strix Halo** machine with 121 GiB unified memory.
Original work added in this fork is MITNC-1.0. That license is
source-available, not OSI Open Source. Upstream Gufo code stays MIT.

## Goal

The goal is maximum speed at the quality this model and quant already give.
DeepSeek-V4.1-Flash-1214 `UD-Q2_K_XL` stays the quality bar
(Top-1 **94.52%**, KLD **0.0369** vs BF16). Speed only counts if that
quality holds on the three tasks that matter here: coding, thinking /
agent work, and multilingual output.

Other public stacks often look faster because they drop quality: IQ2,
EXL3 ~1.6 bpw, or another pack with lower Top-1 and higher KLD. That gap
is large on those three tasks. IQ2 was measured against this Q2 gate and
rejected (Top-1 **92.93%**, KLD **0.0635**; multilingual KLD **+76%**).
A faster wrong answer is a failed run.
[Comparison with other stacks](#comparison-with-other-stacks) keeps
quality, fit, and speed in separate columns. Do not read it as a
single tok/s ranking.

Start here:

| Doc | What it is |
|---|---|
| [`docs/strix-halo/SYSTEM.md`](docs/strix-halo/SYSTEM.md) | Machine, model pack, serve flags |
| [`docs/strix-halo/QUALITY.md`](docs/strix-halo/QUALITY.md) | Three workflow tasks and quality gates |
| [`docs/strix-halo/diary/README.md`](docs/strix-halo/diary/README.md) | Full decision diary, Steps 0–115 |
| [`docs/strix-halo/diary/INDEX.md`](docs/strix-halo/diary/INDEX.md) | Evidence map |
| [`NOTICE.MITNC.md`](NOTICE.MITNC.md) | MIT for upstream Gufo, MITNC-1.0 for our work |

The measured code is on branch `strix-halo/ds41-step48`. Rebuild and retest
on your own box. Weights and binaries are not in this repo.

## What this machine had to solve

Q2 routed experts are about 178–190 GiB. They do not fit in 121 GiB, so
the engine streams experts from NVMe. Early live decode sat at
**3.7–5.8 tok/s per chat**.

## Results

Numbers below are from the [diary](docs/strix-halo/diary/README.md).
Do not compare two cells unless the date, cache size, and bench match.
Read the [diary](docs/strix-halo/diary/README.md) before you compare.

16 Dec to 22 Dec is a speed gain, not a loss. The first live night was
about **5 tok/s per chat**. 22 Dec one-stream SPSC is **26.1 / 28.3**.
31 Dec production, dual ring, isolated window: SPSC **28.3 / 32.7**,
warm `code_t0` median **43.0**, unique 120k prefill **1466.7 tok/s**.

The drop that the table can look like is **17 Dec → 22 Dec**. 17 Dec
peak used an **85 GiB** expert cache. On 19 Dec the cache left 85 GiB
to keep the 8 GiB RAM floor: first 76 GiB, then 80 GiB. [Step 22](docs/strix-halo/diary/README.md#step-22--decode-30--21-check-2026-12-19-02510300)
at 76 GiB measured SPSC median **31.0 → 27.2**. [Step 24](docs/strix-halo/diary/README.md#step-24--diary-benches-rerun-at-cache-80-gib-2026-12-19-03140338)
at 80 GiB measured SPSC median **27.8**. 22 Dec live uses that 80 GiB
cache. 21 Dec live SPSC was **26.3 / 28.4** tok/s, so 22 Dec did not
drop versus 21 Dec. The 31 Dec column is the frozen dual-ring build
`55655611`, not a live chat rerun.

### Decode

| Metric | Start, 16 Dec | Peak live, 17 Dec, 85 GiB | Live rerun, 22 Dec, 80 GiB | Production, 31 Dec, dual ring |
|---|---:|---:|---:|---:|
| Thinking / agent decode, multi-chat | 3.7–5.8 tok/s per chat | — | not remeasured | not remeasured |
| Thinking / agent decode, one stream | 9.7–13.5 tok/s | SPSC 31.9–35.0 tok/s | SPSC 26.1 / 28.3 tok/s | SPSC 28.3 / 32.7 tok/s |
| Warm coding decode | — | `det_code` 31.8–33.0 tok/s | `code_t0` 43.3 / 41.6 / 43.6 tok/s | `code_t0` 40.4 / 43.8 / 43.0 tok/s |
| Multilingual `pt_en` | — | 25.0–28.8 tok/s | 24.0 tok/s | 24.7 tok/s |
| Route hits | 91–96% | 99.9% | not recorded; [see diary](docs/strix-halo/diary/README.md#live-speed-rerun-2026-12-22-15341547) | not recorded |
| Bytes read / token | 120–240 MiB | 4.01 MiB | not recorded; [see diary](docs/strix-halo/diary/README.md#live-speed-rerun-2026-12-22-15341547) | not recorded |

Current production decode, 31 Dec, dual ring:

| Metric | tok/s |
|---|---:|
| Thinking / agent decode, one stream | SPSC 28.3 / 32.7 |
| Warm coding decode | `code_t0` 40.4 / 43.8 / 43.0 |
| Multilingual `pt_en` | 24.7 |

The 16 Dec start row is the first live night, `batched-w3` / `batched-w5`.
The 9.7–13.5 row is the same thinking prompt on one stream, GPU alone.

Warm coding on 17 Dec is `det_code`. Warm coding on 22 Dec and 31 Dec is
`code_t0`. Those coding benches are not the same prompt as `det_code`.
[Step 24](docs/strix-halo/diary/README.md#step-24--diary-benches-rerun-at-cache-80-gib-2026-12-19-03140338) on 19 Dec, already
at 80 GiB, measured warm `code_t0` **40.2–42.7 tok/s**. 31 Dec median
warm `code_t0` is **43.0 tok/s**.

### Prefill

| Bench | tok/s |
|---|---:|
| Start, 16 Dec, ~15k cold | ~199 |
| Peak, 17 Dec, long cold | 444.8 |
| Peak, 17 Dec, first prompt after restart | 760.8 |
| 22 Dec unique 8k after the decode suite | 607.6 |
| 22 Dec unique 8k context sweep | 738.8 |
| 31 Dec unique 8k after the decode suite | 685.2 |
| 31 Dec unique 8k context sweep | 802.7 |
| 31 Dec unique 120k context sweep | 1466.7 |

The 22 Dec coding median was **43.3 tok/s**. The 31 Dec coding median
was **43.0 tok/s**.

### Context sweep, 31 Dec, unique prompts

Production `55655611`, dual ring, isolated window, cache empty per cell.

| Prompt | Prefill tok/s | Decode tok/s |
|---|---:|---:|
| 2,048 | 255.2 | 22.7 |
| 8,192 | 802.7 | 30.2 |
| 32,768 | 1,310.8 | 25.8 |
| 65,536 | 1,398.8 | 20.6 |
| 100,000 | 1,419.7 | 23.5 |
| 120,000 | 1,466.7 | 24.4 |

22 Dec live sweep, for the older column: 2,048 **187.0 / 20.3**,
8,192 **738.8 / 28.1**, 32,768 **1,166.5 / 28.2**, 65,536 **1,192.6 / 25.3**,
100,000 **1,191.5 / 24.7**, 120,000 **1,218.1 / 26.2**.

### Quality gates, 31 Dec

| Gate | Result |
|---|---|
| CRT `$23.30 / $0.05` | 466 pass |
| CALC `18*4` | 72 pass |
| bat/ball | `$0.05` pass |
| Needle `KX-44821` at 8k / 32k / 64k / 100k | 5/5 on all four |

A speed win that fails a gate is a reject. Unbounded cache-aware routing
once reached 36.4 tok/s and failed CRT (`769` vs `466`).

Later isolated checks on 22–25 Dec did not change production. Step 64
tried a looser 120k prefetch gate: TTFT fell about 9%, but NVMe bytes
rose 32% and 64k fill slowed about 8%, so that line stayed closed.
Dense-tensor overlays failed the quality gate. A 82 GiB expert cache
broke the memory floor. A Gufo v0.45.0 port improved some solo TTFT
numbers and lost mixed decode. Production stayed Step 48 with the
80 GiB cache.
On 26 Dec the disk prefix cache went from 8 GiB to 16 GiB with a 7-day
age cap. Later `origin/main` merges, a U2 first-chunk patch, and a
96 MiB metadata-allowance candidate were measured and not promoted.
[Steps 63–87](docs/strix-halo/diary/README.md).

On 29 Dec `#2162` raised long prefill and left decode flat. The first
promote failed because the first-token preview and DSpark disagreed at
`temperature=1`. After that fix, production moved to `ca0558c6`.
On 30 Dec a dual-NVMe whole-expert ring raised context prefill about
**22%** and cut restart `/ready` from **39.0 s** to **26.0 s**. Decode
stayed flat. Production froze at `55655611` on 31 Dec.
[Steps 89–115](docs/strix-halo/diary/README.md).

### Dual-ring window, 30 Dec, unique prompts

This is the promotion A/B. The 31 Dec tables above are the later
production remeasure of the same binary.

| Prompt | Single-ring prefill | Dual-ring prefill |
|---|---:|---:|
| 2,048 | 240.5 | 294.6 |
| 8,192 | 741.4 | 803.2 |
| 32,768 | 1,097.4 | 1,345.0 |
| 65,536 | 1,166.5 | 1,417.3 |
| 100,000 | 1,174.8 | 1,443.8 |
| 120,000 | 1,197.4 | 1,480.8 |

Warm coding decode on that window stayed **42.9 → 42.6 tok/s**. These
cells are not the 22 Dec live table.

The published multilingual slice is `pt_en`. The quality bar is
multilingual, not only Portuguese and English.

## Comparison with other stacks

This table is a map, not a head-to-head bench. No other stack was
rerun on this box for this README. Quality numbers that share the
Unsloth 418K / BF16 gate can sit in one column. Speed numbers from
another machine, another pack, or another harness cannot.

Sources: [IQ2 vs Q2 quality](docs/strix-halo/diary/README.md#reference-comparison--ud-iq2_xxs-vs-ud-q2_k_xl-vs-base-ud-q8_k_xl--bf16),
[other engines checked](docs/strix-halo/diary/README.md#step-0--from-first-boot-5-toks-to-the-22-toks-ab),
[HTR / EXL3](docs/strix-halo/diary/README.md#step-34--hawgauto-htr-vs-exl3-kld4-2026-12-20-20452055),
[Loom on 121 GiB](docs/strix-halo/diary/README.md#step-43--loom--trellis--hrx-as-a-gufo-alternative-2026-12-21-13361405),
[22 Dec live rerun](docs/strix-halo/diary/README.md#live-speed-rerun-2026-12-22-15341547).

### Same quality gate

Unsloth DeepSeek-V4.1-Flash-1214, 418K tokens, 12 domains, vs BF16.

| Pack | Top-1 | KLD | 6-bench avg | Multilingual KLD |
|---|---:|---:|---:|---:|
| BF16 / `UD-Q8_K_XL` | 100% | 0.0000 | 87.68% | — |
| `UD-Q2_K_XL` (this stack) | 94.52% | 0.0369 | 87.49% | 0.0899 |
| `UD-IQ2_XXS` | 92.93% | 0.0635 | 86.63% | 0.1584 |

IQ2 loses **1.59 pp** Top-1 and **+72%** KLD versus this Q2 pack.
Multilingual KLD is **+76%**. That is why IQ2 stayed rejected.

### Fit and speed

| Stack | Pack | Fits 121 GiB | Quality | Decode |
|---|---|---|---|---|
| This stack, 22 Dec, 80 GiB cache | `UD-Q2_K_XL` | yes, experts stream from NVMe | Unsloth gate above | measured here: SPSC **26.1 / 28.3**; `code_t0` **41.6–43.6**; `pt_en` **24.0** |
| Same Q2 pack on our stack, IQ2 swap | `UD-IQ2_XXS` | easier cache residency | fails the Q2 gate | not measured here; diary projection only, `~34–38` warm |
| Upstream Gufo, published Q2 | `UD-Q2_K_XL` | no: **144 GiB** cache on a ~192 GB machine | same Q2 pack | published **23** DSpark / **16.6** plain |
| IQ2 published on 128 GB | `UD-IQ2_XXS` | yes, cache holds ~99% of IQ2 experts | fails the Q2 gate | published **26** |
| Loom IQ2 | `UD-IQ2_XXS` | no: package asks for **≥177 GiB** free | fails the Q2 gate | Gorgon 192 GB: **28.7–31.8**; do not place that beside this box |
| llama.cpp on this Q2 file | `UD-Q2_K_XL` | streamed experts miss into DRAM | same pack | diary class **6–8**, not a published side-by-side |
| Crucible | EXL3 ~1.6 bpw | one Strix Halo report | tekosML Top-1 **80.48%** on the HTR harness, not Unsloth | reported **21.9–31** |
| HTR 1.55 | HTR ~1.55 bpw | resident claim ~112 GiB | Top-1 **86.02%**, KL **0.2036**, HTR harness | no published gfx1151 DeepSeek tok/s |
| HTR K3Plus | HTR 3.125 bpw | no: **208 GiB** resident | Top-1 **92.47%**, KL **0.0738**, HTR harness | does not fit this RAM |
| Lucebox | fp2 pack | — | KL ~**0.19** vs Q2 **0.037** | reported **26** |

Do not compare Gorgon prefill **1147–1448** with the **738.8** tok/s
8k number above. That Loom run is resident IQ2 on 192 GB.

The 17 Dec **85 GiB** peak stays in the internal decode table. It is
not a competitor row.

---

# Gufo: The ***Open Source*** AMD Ryzen AI engine

<p align="center">
  <img src="assets/gufo-logo.jpg" alt="Gufo logo" width="180">
</p>

<p align="center">
  <a href="https://github.com/gufo-org/gufo/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/gufo-org/gufo?label=release&amp;logo=github&amp;style=flat&amp;labelColor=141714&amp;color=2f5d3a"></a>
  <a href="https://gufo.blog/docs"><img alt="Documentation" src="https://img.shields.io/badge/docs-gufo.blog-2f5d3a?logo=readthedocs&amp;logoColor=white&amp;style=flat&amp;labelColor=141714&amp;color=2f5d3a"></a>
  <a href="docs/extension-api.md#versions"><img alt="Extension API series" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fgufo-org%2Fgufo%2Fmain%2Finclude%2Fgufo%2Fext%2Fapi-series.json&amp;query=%24.minor&amp;prefix=0.&amp;label=extension%20API&amp;logo=cplusplus&amp;style=flat&amp;labelColor=141714&amp;color=2f5d3a"></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/github/license/gufo-org/gufo?logo=opensourceinitiative&amp;logoColor=white&amp;style=flat&amp;labelColor=141714&amp;color=2f5d3a"></a>
</p>

<p align="center">
  <a href="https://gufo.blog/blog"><img alt="Blog" src="https://img.shields.io/badge/blog-gufo.blog-2f5d3a?logo=rss&amp;logoColor=white&amp;style=flat&amp;labelColor=141714"></a>
  <a href="https://huggingface.co/gufo-org"><img alt="Hugging Face" src="https://img.shields.io/badge/hugging%20face-gufo--org-2f5d3a?logo=huggingface&amp;style=flat&amp;labelColor=141714"></a>
  <a href="https://x.com/gufoengine"><img alt="Follow on X" src="https://img.shields.io/badge/follow-%40gufoengine-2f5d3a?logo=x&amp;logoColor=white&amp;style=flat&amp;labelColor=141714"></a>
</p>

Gufo is an open-source inference engine for AMD Ryzen AI machines with
unified memory: Strix Halo, Gorgon Halo, Strix Point and Gorgon Point, from
32 GiB to 192 GiB. It serves language and vision, embedding, reranking, speech
recognition, speech synthesis, image, video and music models over
OpenAI-compatible APIs, from a single binary with kernels tuned
for RDNA 3.5. It runs on Linux, where releases are built and tested, and
natively on Windows.

Gufo supports at most two models per slot of each class, the best that fit,
and checks each one against the original before optimizing it. Its cache is built for coding agents that
resend long conversations, and extensions let you bring your own model. Large
models can also run across [two machines](docs/two-machines/README.md) joined by USB4.

## Choose a model

<p align="center">
  <img src="docs/figures/model-classes.svg" alt="Gufo runs on five AMD machines with 32 to 192 GiB of memory; its models fall into classes, each class has slots of at most two models, and the class decides what one machine can run at once." width="760">
</p>

<p align="center"><em>The machine sets the memory; the class sets what fits in it.</em></p>

A model's **class** is its size and architecture: dense models read every
weight for every token, mixtures of experts (MoE) only a few billion. The class
decides its speed and how much memory it leaves for other models, such as a
**companion** that adds voice or search to a text model. Each class has slots
of at most two models: one for a text class, one per task for companions
(embedding, reranking, speech to text, text to speech, and decision, which is
in progress) and studio models
(image, video, music, and 3D, which is in progress).

[Models](docs/models/README.md#choose-a-model) defines each class and what fits
beside it; the table below gives each model's peak memory.

## Models

<!-- BEGIN GENERATED README MODELS -->
| Model | Class | Memory | What it does | Weights license |
| --- | --- | ---: | --- | --- |
| [DeepSeek V4.1 Flash](docs/models/deepseek-v4.1-flash.md) | Frontier | 123 GiB | Text and images, experts streamed from SSD | MIT |
| [Qwen3.8 Flash-Next](docs/models/qwen3.8-flash-next.md) | Large MoE | 91-96 GiB | Text and images | [Qwen Community License 1.0](https://huggingface.co/Qwen/Qwen3.8-Flash-Next/blob/main/LICENSE) |
| [NemoChonk Nano 95B-A7B](docs/models/nemochonk-nano.md) | Large MoE | 61-70 GiB | Text and images | [Mistral 5 Ecosystem Open Weight License](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview/blob/main/LICENSE.md); model-as-a-service providers and companies over $1B in revenue need a separate license |
| [Qwen3.8 27B](docs/models/qwen3.8-27b.md) | Medium dense | 35-38 GiB | Text and images | Apache 2.0 |
| [Qwen4 35B-A3B](docs/models/qwen4-35b-a3b.md) | Medium MoE | 35-39 GiB | Text and images | Apache 2.0 |
| [Inkling 2 Mini](docs/models/inkling-2-mini.md) | Medium MoE | 32-34 GiB | Text and images | Apache 2.0 |
| [EmbeddingGemma 2](docs/models/embeddinggemma-2.md) | Embedding | 1.1 GiB | Embeddings for text, images, audio and video | Apache 2.0 |
| [Qwen3-Reranker 0.6B](docs/models/qwen3-reranker-0.6b.md) | Reranking | 3.0 GiB | Reranking search results | Apache 2.0 |
| [Qwen3-ASR 1.7B](docs/models/qwen3-asr.md) | Speech to text | 5.1 GiB | Speech to text | Apache 2.0 |
| [Qwen3-TTS 1.7B](docs/models/qwen3-tts.md) | Text to speech | 6.5 GiB | Text to speech and voice cloning | Apache 2.0 |
| Work in progress | Decision | | Typed answers about text and media | |
| [Qwen-Image-2.1](docs/models/qwen-image-2.1.md) | Image | 30-35 GiB | Image generation and editing | [Qwen Research License](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE), non-commercial |
| [Qwen-Image-2.1-Turbo](docs/models/qwen-image-2.1.md#qwen-image-21-turbo) | Image | 30-35 GiB | Eight-step image generation and editing | [Qwen Research License](https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo/blob/main/LICENSE), non-commercial |
| [MiniMax H3](docs/models/minimax-h3.md) | Video | Not measured | Video with sound | [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE) |
| [YuE2 3B](docs/models/yue2.md) | Music | Not measured | Songs from a style and lyrics | CC BY-NC 4.0, non-commercial |
| Work in progress | 3D | | 3D objects from text or images | |
<!-- END GENERATED README MODELS -->

Each model page lists the files to download, the modes and the measured speed.
Gufo's own code is MIT; the weights keep their publishers' terms.

Extensions add more models without changing Gufo. With `gufo` set up as in the
[quickstart](#quickstart), install a reviewed one from the
[extension registry](https://github.com/gufo-org/gufo-extension):

```sh
gufo extension install lfm3
```

[Extensions](docs/extensions.md) explains what that runs and how to trust it;
the [catalogue](https://gufo.blog/extensions) lists the official and community
extensions.

Gufo also runs [Loom packages](docs/models/loom.md): every
[loom-fun](https://huggingface.co/loom-fun) text package, on AMD's Loom
kernels, served through the same APIs. Each package keeps its own model's
license.

## Quickstart

This is the short form of the [quickstart](docs/quickstart.md): it runs Gufo in
its container and serves Qwen4 35B-A3B, which needs about 40 GiB of free memory.

Define `gufo` to run in the container, with the GPU and a writable models folder:

```sh
mkdir -p models
gufo() {
  podman run --rm -it --network host \
    --userns=keep-id:uid=1000,gid=1000 --group-add keep-groups \
    --device /dev/kfd --device /dev/dri --device /dev/accel/accel0 \
    --ulimit memlock=-1 \
    -e GUFO_MODELS_DIR=/models -v ./models:/models \
    -v gufo-extensions:/home/gufo/.local/share/gufo/extensions \
    ghcr.io/gufo-org/toolboxes/gufo-runtime:latest gufo "$@"
}
```

Download the model and its DFlash2 draft model, about 37 GB; Gufo checks every
file:

```sh
gufo model install qwen4-35b-a3b-q4
```

Serve the model, then ask it something from another terminal:

```sh
gufo serve llm --model qwen4-35b-a3b-q4 --served-model-name qwen \
  --speculative dflash2 \
  --dflash-model /models/qwen4-35b-a3b-q4/Qwen4-35B-A3B-DFlash2-Q4_K_M.gguf

curl http://localhost:8080/v1/chat/completions -H "Content-Type: application/json" \
  -d '{"model": "qwen", "messages": [{"role": "user", "content": "Say something"}]}'
```

Any OpenAI client works with the base URL `http://localhost:8080/v1`: Open
WebUI, the OpenAI SDKs, Codex and other agents. With less than 64 GiB of
memory, pick a model that fits from [models](docs/models/README.md#memory). If
the GPU isn't found, run `gufo diagnose` and see
[troubleshooting](docs/troubleshooting.md#the-gpu-isnt-found). For the Debian
or Arch Linux package, Nix, a source build or Windows, see
[install](docs/install/README.md).

## Documentation

The documentation is on [gufo.blog/docs](https://gufo.blog/docs), one version
per release, and in [`docs/`](docs/README.md) for the development version.

- **Get started:** [install](docs/install/README.md), [models](docs/models/README.md),
  [command line](docs/cli/README.md), [server API](docs/server/README.md).
- **Run it well:** [cache](docs/cache.md),
  [troubleshooting](docs/troubleshooting.md), [benchmarks](docs/benchmarks.md),
  [versions](docs/versions.md).
- **Extend it:** [extensions](docs/extensions.md),
  [writing an extension](docs/writing-extensions.md),
  [extension API](docs/extension-api.md).

The [changelog](CHANGELOG.md) and [releases](https://github.com/gufo-org/gufo/releases)
list what changed.

## Principles

- **Unified memory.** Every kernel is written for AMD's unified-memory APUs and
  tuned on Strix Halo. The memory decides which classes fit; two machines
  together serve what one can't hold.
- **The best models per slot.** Each slot of a class holds at most two models.
  Fewer models means less code to maintain and more time to optimize and test
  each one. Each model keeps its own kernels, so a change to one can't break
  another.
- **Quality before speed.** Every model has a quality report that compares it
  with an independent reference; an optimization that changes the output isn't
  one.
- **Real workloads.** Concurrent requests, cancellation and long conversations
  are first-class, not afterthoughts.
- **Small production footprint.** Few runtime dependencies; development and
  reference tools stay out of the package.

## Contributing

Contributions are welcome: Gufo needs the Ryzen AI community to keep
improving. [CONTRIBUTING.md](CONTRIBUTING.md) explains what belongs in Gufo
and what belongs in an extension. To add a model without changing Gufo,
[write an extension](docs/writing-extensions.md).

## License

Gufo's original code is [MIT licensed](LICENSE). Its design builds on other
open-source engines, listed in [reference projects](docs/reference-projects.md). Adapted code and dependencies
keep their own notices in [NOTICE](NOTICE),
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and `licenses/`, installed
under `share/licenses/gufo`. Model weights aren't bundled and keep their
publishers' terms.

Original work added in this fork is [MITNC-1.0](LICENSE.MITNC). See
[NOTICE.MITNC.md](NOTICE.MITNC.md).
