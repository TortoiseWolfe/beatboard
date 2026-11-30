"""The gap test (beatboard issue 27): render a song for each seed with the studio's own code and look for blank echo in the
model's finished latents (before the decoder), the place the gaps are made. Exit 1 when any seed has a run.

Run it inside the studio image (the one built from ACE-Step-1.5 with the NVIDIA card), never on the host:
  python echo_check.py OUTDIR SEED[,SEED...] [--variants base,untiled,nodcw] [--page band-wagon-jingle.md] [--section n07]
Variants: base (as the studio's API sends it) | untiled (decode in one piece) | nodcw (the wavelet correction off).
The request is the one the 6 Nov sweep used: the n07 prompt of the jingle page, 150 s, 124 bpm, turbo model, 8 steps, shift 3,
ode, DCW at its default (on), tiled decode. Per seed and variant it writes OUTDIR/<variant>-s<seed>/ with the wav, latents.pt and dist.json (the
distance of every frame to the blank it was given, which the unit tests use as a fixture).
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, "/app")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blank_echo  # noqa: E402  (the guard's own decisions, so the test and the patch can never disagree)


def main(argv):
    import torch
    from acestep.handler import AceStepHandler
    from acestep.llm_inference import LLMHandler
    from acestep.inference import GenerationParams, GenerationConfig, generate_music

    out, seeds = argv[0], [int(s) for s in argv[1].split(",")]
    page = argv[argv.index("--page") + 1] if "--page" in argv else "/work/band-wagon-jingle.md"
    section = argv[argv.index("--section") + 1] if "--section" in argv else "n07"
    text = open(page).read().split(f"### {section}: ")[1].split("\n### ")[0]
    lyrics = text.split("```")[1].strip("\n") + "\n"
    style = re.search(r'Style: "(.*?)"', text).group(1)
    variants = argv[argv.index("--variants") + 1].split(",") if "--variants" in argv else ["base"]
    os.makedirs(out, exist_ok=True)

    h = AceStepHandler()
    msg, ok = h.initialize_service(project_root="/app", config_path="acestep-v15-turbo", device="auto", use_flash_attention=True,
                                   offload_to_cpu=True, offload_dit_to_cpu=False)
    print("init:", ok, flush=True)
    llm = LLMHandler()
    saved = {}
    orig = h._decode_generate_music_pred_latents

    def wrapped(pred_latents, progress, use_tiled_decode, time_costs):
        saved["lat"] = pred_latents.detach().float().cpu().clone()
        if saved.get("untiled"):
            use_tiled_decode = False
        return orig(pred_latents, progress, use_tiled_decode, time_costs)

    h._decode_generate_music_pred_latents = wrapped
    failed = 0
    silence = torch.load("/app/checkpoints/acestep-v15-turbo/silence_latent.pt", map_location="cpu", weights_only=True).float()[0].T
    for seed in seeds:
        for var in variants:
            saved.clear()
            saved["untiled"] = var == "untiled"
            extra = {"dcw_enabled": False} if var == "nodcw" else {}
            params = GenerationParams(task_type="text2music", caption=style, lyrics=lyrics, bpm=124, timesignature="4", vocal_language="en",
                                      duration=150.0, inference_steps=8, guidance_scale=7.0, shift=3.0, infer_method="ode", seed=seed,
                                      thinking=False, use_cot_caption=False, use_cot_language=False, **extra)
            cfg = GenerationConfig(batch_size=1, use_random_seed=False, seeds=[seed], audio_format="wav")
            d = os.path.join(out, f"{var}-s{seed}")
            os.makedirs(d, exist_ok=True)
            t0 = time.time()
            r = generate_music(h, llm, params=params, config=cfg, save_dir=d)
            if not r.success:
                print(f"{var} seed {seed}: render FAILED {str(r.status_message)[:200]}")
                failed += 1
                continue
            lat = saved["lat"][0]                                                # [frames, 64]
            dist = (lat - silence[: lat.shape[0]]).norm(dim=1).tolist()
            runs = blank_echo.found_runs(dist)
            torch.save(saved["lat"], os.path.join(d, "latents.pt"))
            with open(os.path.join(d, "dist.json"), "w") as f:
                json.dump([round(x, 2) for x in dist], f)
            print(f"{var} seed {seed}: {len(runs)} blank-echo runs in the finished latents {runs} (median distance {blank_echo.median(dist):.1f}); "
                  f"{'FAIL' if runs else 'PASS'}; {round(time.time() - t0)} s; wav {[a.get('path') for a in r.audios]}", flush=True)
            failed += 1 if runs else 0
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
