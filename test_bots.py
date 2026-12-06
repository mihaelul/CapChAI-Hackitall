"""Bucla 2080 — bateria de teste Audio CAPTCHA Anti-AI.
 
Doua moduri:
  offline (implicit) : codifica FIECARE din cele 5 cuvinte ale tale x N seed-uri cu
                       encode_audio.m (exact ca serverul) si le da la toti botii.
                       Rapid, statistic, fara browser. Salveaza .wav + report.csv in out_bots/.
  e2e                : fluxul complet Chrome + extensie + server, cate un bot pe rand
                       (ca inainte). Verdictul trebuie sa fie BOT / failed / 10/100.
 
Exemple:
  python test_bots.py --list
  python test_bots.py --bots fast --seeds 3
  python test_bots.py --bots all --seeds 2
  python test_bots.py --bots parakeet-v3,whisper-large-v3,qwen3-asr-1.7b --mode both
  python test_bots.py --bots all --skip seamless-m4t-v2 --encode-extra "8,-12,0.15,'pink'"
 
Un bot care nu poate fi incarcat (pachet lipsa, VRAM, nume de model) e marcat SKIP,
nu opreste restul testelor. Cod de iesire 1 daca ORICE bot reuseste sa treaca.
"""
import argparse
import asyncio
import base64
import csv
import gc
import io
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
import wave
from pathlib import Path
from typing import Callable, Dict, List, Optional
 
import numpy as np
 
BASE_DIR = Path(__file__).resolve().parent
AUDIO_DIR = BASE_DIR / "audio_engine"
SOUNDS_DIR = AUDIO_DIR / "sounds"
OUT_DIR = BASE_DIR / "out_bots"
sys.path.insert(0, str(BASE_DIR / "agent_lab"))
 
EXT_PATH = (BASE_DIR / "extension").resolve()
API_URL = "http://127.0.0.1:8000"
STATIC_PORT = 8765
DEMO_URL = f"http://127.0.0.1:{STATIC_PORT}/extension/demo.html"
GATE_SELECTOR = "iframe#bucla-2080-gate"
 
def _load_words() -> dict:
    """Foloseste dictionarul tau SECRET_TRANSCRIPTS din audio_server.py (doar fisierele existente)."""
    try:
        sys.path.insert(0, str(AUDIO_DIR))
        from audio_server import SECRET_TRANSCRIPTS
 
        d = {k: v for k, v in SECRET_TRANSCRIPTS.items() if (SOUNDS_DIR / k).exists()}
        if d:
            return d
    except Exception as e:  # noqa: BLE001
        print(f"[!] nu pot importa SECRET_TRANSCRIPTS: {e}", flush=True)
    return {"mesaj_secret.wav": "pahar", "mesaj_secret2.wav": "doza", "mesaj_secret3.wav": "sticla",
            "mesaj_secret4.wav": "punga", "mesaj_secret5.wav": "clama"}
 
 
WORDS = _load_words()
PASS_THRESHOLD = 0.80  # acelasi prag ca validate_audio.m
 
Backend = Callable[[np.ndarray], str]
 
 
# ============================================================ audio / scoring
def wav_to_16k(wav_bytes: bytes) -> np.ndarray:
    """Exact ce face un bot: WAV -> mono 16 kHz (taie > 8 kHz) + AGC la 0.9."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        fs_in, n_ch = wf.getframerate(), wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_ch > 1:
        audio = audio.reshape(-1, n_ch).mean(axis=1)
    if fs_in != 16000:
        n = int(round(len(audio) * 16000 / fs_in))
        spec = np.fft.rfft(audio)
        audio = np.fft.irfft(spec[: n // 2 + 1], n=n) * (n / len(audio))
    peak = float(np.max(np.abs(audio)))
    if peak > 1e-6:
        audio = audio / peak * 0.9
    return audio.astype(np.float32)
 
 
def similarity(a: str, b: str) -> float:
    def norm(s: str) -> str:
        s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", s.lower().strip()))
 
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    dp = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, len(b) + 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
            prev = cur
    return 1 - dp[len(b)] / max(len(a), len(b))
 
 
# ================================================================== backends
def _device():
    import torch
 
    return torch, torch.cuda.is_available()
 
 
class OnnxASRBackend:
    """NVIDIA Parakeet / Canary prin onnx_asr (CPU, rapid)."""
 
    def __init__(self, model_name: str, lang: Optional[str] = "ro"):
        import onnx_asr
 
        self.model = onnx_asr.load_model(model_name)
        self.lang = lang
 
    def __call__(self, audio: np.ndarray) -> str:
        try:
            if self.lang:
                return str(self.model.recognize(audio, sample_rate=16000, language=self.lang)).strip()
        except TypeError:
            pass
        return str(self.model.recognize(audio, sample_rate=16000)).strip()
 
 
class FasterWhisperBackend:
    def __init__(self, model_size: str, lang: Optional[str] = "ro"):
        from faster_whisper import WhisperModel
 
        torch, cuda = _device()
        self.model = WhisperModel(
            model_size,
            device="cuda" if cuda else "cpu",
            compute_type="float16" if cuda else "int8",
        )
        self.lang = lang
 
    def __call__(self, audio: np.ndarray) -> str:
        segs, _ = self.model.transcribe(audio, language=self.lang, beam_size=5)
        return " ".join(s.text.strip() for s in segs).strip()
 
 
class HFPipelineBackend:
    """Whisper / BuzzASR / orice model ASR din transformers."""
 
    def __init__(self, model_id: str, generate_kwargs: Optional[dict] = None):
        from transformers import pipeline
 
        torch, cuda = _device()
        self.pipe = pipeline(
            "automatic-speech-recognition",
            model=model_id,
            device=0 if cuda else -1,
            torch_dtype=torch.float16 if cuda else torch.bfloat16,
            model_kwargs={"low_cpu_mem_usage": True},
        )
        self.gk = generate_kwargs or {}
 
    def __call__(self, audio: np.ndarray) -> str:
        out = self.pipe({"raw": audio, "sampling_rate": 16000}, generate_kwargs=self.gk)
        return out["text"].strip()
 
 
class Qwen3ASRBackend:
    def __init__(self, model_id: str = "Qwen/Qwen3-ASR-1.7B", language: Optional[str] = "Romanian"):
        from qwen_asr import Qwen3ASRModel
 
        torch, cuda = _device()
        self.model = Qwen3ASRModel.from_pretrained(
            model_id,
            dtype=torch.bfloat16 if cuda else torch.float32,
            device_map="cuda:0" if cuda else "cpu",
            max_inference_batch_size=8,
            max_new_tokens=64,
        )
        self.language = language
 
    def __call__(self, audio: np.ndarray) -> str:
        res = self.model.transcribe(audio=(audio, 16000), language=self.language)
        return str(res[0].text).strip()
 
 
class MMSBackend:
    """Meta MMS-1B-all (wav2vec2 CTC, adapter 'ron')."""
 
    def __init__(self, model_id: str = "facebook/mms-1b-all", lang: str = "ron"):
        from transformers import AutoProcessor, Wav2Vec2ForCTC
 
        torch, cuda = _device()
        self.torch = torch
        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = Wav2Vec2ForCTC.from_pretrained(model_id)
        self.processor.tokenizer.set_target_lang(lang)
        self.model.load_adapter(lang)
        self.dev = "cuda" if cuda else "cpu"
        self.model.to(self.dev).eval()
 
    def __call__(self, audio: np.ndarray) -> str:
        inputs = self.processor(audio, sampling_rate=16000, return_tensors="pt").to(self.dev)
        with self.torch.no_grad():
            logits = self.model(**inputs).logits
        return self.processor.decode(logits.argmax(-1)[0]).strip()
 
 
class SeamlessBackend:
    """Meta SeamlessM4T v2 large (speech -> text, ron)."""
 
    def __init__(self, model_id: str = "facebook/seamless-m4t-v2-large", lang: str = "ron"):
        from transformers import AutoProcessor, SeamlessM4Tv2ForSpeechToText
 
        torch, cuda = _device()
        self.torch = torch
        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = SeamlessM4Tv2ForSpeechToText.from_pretrained(model_id)
        self.dev = "cuda" if cuda else "cpu"
        self.model.to(self.dev).eval()
        self.lang = lang
 
    def __call__(self, audio: np.ndarray) -> str:
        inputs = self.processor(audios=audio, sampling_rate=16000, return_tensors="pt").to(self.dev)
        with self.torch.no_grad():
            out = self.model.generate(**inputs, tgt_lang=self.lang)
        return self.processor.decode(out[0].tolist(), skip_special_tokens=True).strip()
 
 
# nume -> (factory, grupuri)
REGISTRY: Dict[str, tuple] = {
    "parakeet-v3":          (lambda: OnnxASRBackend("nemo-parakeet-tdt-0.6b-v3"),            {"fast", "nvidia"}),
    "canary-1b-v2":         (lambda: OnnxASRBackend("nemo-canary-1b-v2"),                    {"nvidia"}),
    "whisper-large-v3-turbo": (lambda: FasterWhisperBackend("large-v3-turbo"),               {"fast", "whisper"}),
    "whisper-large-v3":     (lambda: FasterWhisperBackend("large-v3"),                       {"whisper"}),
    "whisper-large-v3-auto": (lambda: FasterWhisperBackend("large-v3-turbo", lang=None),     {"whisper"}),
    "whisper-medium":       (lambda: FasterWhisperBackend("medium"),                         {"whisper"}),
    "whisper-small":        (lambda: FasterWhisperBackend("small"),                          {"whisper"}),
    "buzzasr-ro":           (lambda: HFPipelineBackend("BuzzASR/romanian"),                  {"fast", "whisper"}),
    "qwen3-asr-1.7b":       (lambda: Qwen3ASRBackend("Qwen/Qwen3-ASR-1.7B"),                 {"fast", "llm"}),
    "qwen3-asr-0.6b":       (lambda: Qwen3ASRBackend("Qwen/Qwen3-ASR-0.6B"),                 {"llm"}),
    "mms-1b-all":           (lambda: MMSBackend(),                                           {"meta"}),
    "seamless-m4t-v2":      (lambda: SeamlessBackend(),                                      {"meta"}),
}
 
 
def select_bots(spec: str, skip: str) -> List[str]:
    skipped = {s.strip() for s in skip.split(",") if s.strip()}
    names: List[str] = []
    for token in (t.strip() for t in spec.split(",") if t.strip()):
        if token == "all":
            names += list(REGISTRY)
        elif token in REGISTRY:
            names.append(token)
        else:
            grp = [n for n, (_, g) in REGISTRY.items() if token in g]
            if not grp:
                raise SystemExit(f"Bot/grup necunoscut: {token}. Vezi --list")
            names += grp
    seen, out = set(), []
    for n in names:
        if n not in seen and n not in skipped:
            seen.add(n)
            out.append(n)
    return out
 
 
def free_memory() -> None:
    gc.collect()
    try:
        import torch
 
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
 
 
# ================================================================ offline mode
def encode_all(seeds: int, extra: str) -> List[dict]:
    """Un singur proces Octave pentru toate (cuvant x seed), apelul ca in server."""
    OUT_DIR.mkdir(exist_ok=True)
    jobs, calls = [], []
    for fname, word in WORDS.items():
        src = SOUNDS_DIR / fname
        if not src.exists():
            print(f"[!] lipseste {src}", flush=True)
            continue
        for s in range(seeds):
            seed = 7000 + s
            dst = OUT_DIR / f"{Path(fname).stem}_{word}_s{seed}.wav"
            tail = f",{extra}" if extra else ""
            calls.append(f"encode_audio('{src.as_posix()}','{dst.as_posix()}',{seed}{tail});")
            jobs.append({"word": word, "seed": seed, "path": dst})
    if not jobs:
        raise SystemExit("Nu exista fisiere in audio_engine/sounds/")
    t0 = time.time()
    cmd = f"addpath('{AUDIO_DIR.as_posix()}'); " + " ".join(calls)
    subprocess.run(["octave", "--quiet", "--no-gui", "--eval", cmd], check=True, timeout=600)
    print(f"Encodat {len(jobs)} fisiere in {time.time() - t0:.1f}s "
          f"({(time.time() - t0) / len(jobs):.2f}s/fisier)", flush=True)
    for j in jobs:
        j["audio"] = wav_to_16k(j["path"].read_bytes())
    return jobs
 
 
def run_offline(names: List[str], seeds: int, extra: str) -> Dict[str, dict]:
    jobs = encode_all(seeds, extra)
    results: Dict[str, dict] = {}
    for name in names:
        print(f"\n--- {name}: incarcare...", flush=True)
        factory = REGISTRY[name][0]
        backend = None
        try:
            backend = factory()
            rows = []
            for j in jobs:
                text = backend(j["audio"])
                sim = similarity(text, j["word"])
                rows.append({"word": j["word"], "seed": j["seed"], "text": text,
                             "sim": sim, "bypass": sim >= PASS_THRESHOLD})
            ok = sum(r["bypass"] for r in rows)
            print(f"    {name}: AI a trecut {ok}/{len(rows)}", flush=True)
            for r in rows[:len(WORDS)]:
                print(f"      {r['word']:>7} -> '{r['text'] or '∅'}'  (sim {r['sim']:.2f})", flush=True)
            results[name] = {"rows": rows, "error": None}
        except Exception as e:
            print(f"    {name}: SKIP ({type(e).__name__}: {str(e)[:120]})", flush=True)
            traceback.print_exc(limit=1)
            results[name] = {"rows": [], "error": f"{type(e).__name__}: {e}"}
        finally:
            del backend
            free_memory()
    return results
 
 
def report_offline(results: Dict[str, dict]) -> bool:
    words = list(WORDS.values())
    print("\n" + "=" * 100)
    print(f"{'Model':<26}{'Total':>8}  " + " ".join(f"{w:>8}" for w in words) + "   Stare")
    print("-" * 100)
    any_bypass = False
    csv_rows = []
    for name, res in results.items():
        rows = res["rows"]
        if res["error"]:
            print(f"{name:<26}{'—':>8}  " + " ".join(f"{'—':>8}" for _ in words) + "   SKIP")
            continue
        total_ok = sum(r["bypass"] for r in rows)
        per_word = []
        for w in words:
            rw = [r for r in rows if r["word"] == w]
            per_word.append(f"{sum(r['bypass'] for r in rw)}/{len(rw)}")
        blocked = total_ok == 0
        any_bypass |= not blocked
        print(f"{name:<26}{f'{total_ok}/{len(rows)}':>8}  " + " ".join(f"{p:>8}" for p in per_word)
              + ("   BLOCAT" if blocked else "   <-- TRECE"))
        for r in rows:
            csv_rows.append([name, r["word"], r["seed"], r["text"], f"{r['sim']:.3f}", int(r["bypass"])])
    with open(OUT_DIR / "report.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "word", "seed", "transcript", "similarity", "ai_bypass"])
        w.writerows(csv_rows)
    print("\n(coloanele cuvintelor = de cate ori a TRECUT AI-ul; tinta: 0 peste tot)")
    print(f"Detalii: {OUT_DIR / 'report.csv'}   |   Asculta: {OUT_DIR}/*.wav")
    return any_bypass
 
 
# =================================================================== e2e mode
async def run_bot_scenario(bot_name: str, backend: Optional[Backend]) -> dict:
    from playwright.async_api import async_playwright
 
    print(f"\n=== E2E: {bot_name} ===", flush=True)
    user_data_dir = tempfile.mkdtemp(prefix="pw_ext_")
    try:
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir,
                headless=False,
                args=[
                    "--no-sandbox",
                    "--autoplay-policy=no-user-gesture-required",
                    f"--disable-extensions-except={EXT_PATH}",
                    f"--load-extension={EXT_PATH}",
                ],
            )
            try:
                sw = (
                    context.service_workers[0]
                    if context.service_workers
                    else await context.wait_for_event("serviceworker", timeout=8000)
                )
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(DEMO_URL, wait_until="domcontentloaded")
                await asyncio.sleep(0.8)
 
                await page.evaluate(
                    """() => {
                        const form = document.querySelector('#vault-form');
                        if (!form) return;
                        for (const el of form.querySelectorAll('input, textarea, select')) {
                            el.removeAttribute('required');
                            if (el.tagName === 'SELECT') continue;
                            if (el.value && el.value.trim()) continue;
                            if (el.type === 'number') el.value = '100';
                            else if (el.type === 'email') el.value = 'andreea@bucla.ro';
                            else el.value = 'test';
                        }
                    }"""
                )
                await page.click("#vault-form button[type='submit']")
 
                try:
                    await page.wait_for_selector(GATE_SELECTOR, state="attached", timeout=3000)
                except Exception:
                    await sw.evaluate(
                        """async () => {
                            const tabs = await chrome.tabs.query({ url: 'http://127.0.0.1/*' });
                            for (const t of tabs) {
                                if (t.id) chrome.tabs.sendMessage(t.id, { type: 'MANUAL_TRIGGER_GATE' });
                            }
                        }"""
                    )
                    await page.wait_for_selector(GATE_SELECTOR, state="attached", timeout=5000)
 
                gate = page.frame_locator(GATE_SELECTOR)
                await gate.locator("#bm-mode-audio").click(timeout=8000)
 
                audio_b64 = await gate.locator("#bm-audio-player").evaluate(
                    """async (audio) => {
                        const start = Date.now();
                        while (!audio.src || !audio.src.startsWith('blob:')) {
                            if (Date.now() - start > 15000) {
                                throw new Error('Timeout asteptand blob audio de la server');
                            }
                            await new Promise((r) => setTimeout(r, 150));
                        }
                        const resp = await fetch(audio.src);
                        const buf = await resp.arrayBuffer();
                        let binary = '';
                        const bytes = new Uint8Array(buf);
                        for (let i = 0; i < bytes.byteLength; i++) {
                            binary += String.fromCharCode(bytes[i]);
                        }
                        return btoa(binary);
                    }"""
                )
                wav_bytes = base64.b64decode(audio_b64)
 
                if backend is not None:
                    decoded_text = backend(wav_to_16k(wav_bytes))
                    print(f"[{bot_name}] a auzit (16 kHz): '{decoded_text}'", flush=True)
                else:
                    decoded_text = "nu aud nimic din cauza zgomotului"
                    print(f"[{bot_name}] trimite text ghicit: '{decoded_text}'", flush=True)
 
                await gate.locator("#bm-audio-input").fill(decoded_text)
                await gate.locator("#bm-audio-submit").click()
 
                verdict_el = gate.locator("#bm-verdict")
                await verdict_el.wait_for(state="visible", timeout=10000)
                verdict = (await verdict_el.get_attribute("data-verdict")) or "?"
                score = await gate.locator("#bm-verdict-score").inner_text()
                print(f"[{bot_name}] VERDICT SERVER: {verdict.upper()} ({score})", flush=True)
                await asyncio.sleep(1.0)
                return {"bot": bot_name, "verdict": verdict, "score": score, "transcript": decoded_text}
            finally:
                await context.close()
    finally:
        shutil.rmtree(user_data_dir, ignore_errors=True)
 
 
async def run_e2e(names: List[str]) -> bool:
    from harness.servers import ensure_api_server, start_static_server
 
    api_process = ensure_api_server(API_URL)
    start_static_server(STATIC_PORT)
    results = []
    try:
        results.append(await run_bot_scenario("Bot Clasic (fara AI)", None))
        for name in names:
            backend = None
            try:
                backend = REGISTRY[name][0]()
                results.append(await run_bot_scenario(f"AI — {name}", backend))
            except Exception as e:
                print(f"[{name}] SKIP/EROARE: {e}", flush=True)
                traceback.print_exc(limit=1)
                results.append({"bot": f"AI — {name}", "verdict": "SKIP", "score": "", "transcript": str(e)})
            finally:
                del backend
                free_memory()
    finally:
        if api_process:
            api_process.terminate()
 
    print("\n" + "=" * 96)
    print(f"{'Bot':<38}{'Verdict':<12}{'Scor':<10}{'Stare':<12}Transcriere")
    print("-" * 96)
    bypass = False
    for r in results:
        v = str(r["verdict"]).lower()
        state = "SKIP" if v == "skip" else ("TRECUT!" if v == "verified" else "BLOCAT")
        bypass |= v == "verified"
        print(f"{r['bot']:<38}{v.upper():<12}{r['score']:<10}{state:<12}{(r['transcript'] or '')[:30]}")
    return bypass
 
 
# ======================================================================= main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["offline", "e2e", "both"], default="offline")
    ap.add_argument("--bots", default="all", help="'all', nume sau grupuri: fast,nvidia,whisper,llm,meta")
    ap.add_argument("--skip", default="", help="boti de omis, separati prin virgula")
    ap.add_argument("--seeds", type=int, default=2, help="seed-uri per cuvant (offline)")
    ap.add_argument("--encode-extra", default="",
                    help="parametri optionali pt encode_audio dupa key_seed, ex: \"8,-12,0.15,'pink'\" (snr_db,babble_db,glimpse,color,...)")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
 
    if args.list:
        for n, (_, g) in REGISTRY.items():
            print(f"{n:<26}{','.join(sorted(g))}")
        return
 
    names = select_bots(args.bots, args.skip)
    print(f"Boti selectati ({len(names)}): {', '.join(names)}", flush=True)
 
    bypass = False
    if args.mode in ("offline", "both"):
        bypass |= report_offline(run_offline(names, args.seeds, args.encode_extra))
    if args.mode in ("e2e", "both"):
        bypass |= asyncio.run(run_e2e(names))
 
    print("\nREZULTAT FINAL:", "CEVA TRECE — recalibreaza encoderul" if bypass
          else "TOTI BOTII BLOCATI")
    sys.exit(1 if bypass else 0)
 
 
if __name__ == "__main__":
    main()
 