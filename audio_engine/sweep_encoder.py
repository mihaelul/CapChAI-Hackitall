"""Calibrare Audio CAPTCHA Anti-AI — un singur cuvant inteligibil + murmur neinteligibil.
 
Cuvintele si transcrierile se iau (in ordine) din:
  1. --words-json  {"mesaj_secret1.wav": "cuvant", ...}
  2. SECRET_TRANSCRIPTS din audio_server.py (dictionarul tau cu cele 15 cuvinte)
Se folosesc doar fisierele care exista in audio_engine/sounds/.
 
Scrie in out_sweep/:  *.wav (nume clare), summary.csv, summary.txt (clasament).
 
Sweep rapid cu Parakeet (recomandat ca prim pas):
  python audio_engine/sweep_encoder.py --backend parakeet --seeds 1 --snr 8 --babble -14,-12,-10 --glimpse 0,0.15
 
Apoi, pe finalisti, ambele modele:
  python audio_engine/sweep_encoder.py --backend both --seeds 2 --snr 6,8,10 --babble -14,-12,-10
"""
import argparse
import csv
import itertools
import json
import math
import re
import shutil
import subprocess
import sys
import unicodedata
import wave
from pathlib import Path
 
import numpy as np
 
HERE = Path(__file__).resolve().parent
SOUNDS = HERE / "sounds"
OUT = HERE / "out_sweep"
SNR_MIN_HUMAN = 4.0  # sub aceasta valoare vocea e prea acoperita pentru om
 
 
def load_words(json_path):
    if json_path:
        d = json.loads(Path(json_path).read_text(encoding="utf-8"))
    else:
        try:
            sys.path.insert(0, str(HERE))
            from audio_server import SECRET_TRANSCRIPTS as d  # dictionarul tau
        except Exception as e:  # noqa: BLE001
            raise SystemExit(
                f"Nu pot importa SECRET_TRANSCRIPTS din audio_server.py ({e}). "
                f"Foloseste --words-json cu {{\"mesaj_secret1.wav\": \"cuvant\", ...}}"
            )
    d = {k: v for k, v in d.items() if (SOUNDS / k).exists()}
    if not d:
        raise SystemExit(f"Niciun fisier din dictionar nu exista in {SOUNDS}")
    print(f"{len(d)} cuvinte: " + ", ".join(f"{k}={v}" for k, v in d.items()), flush=True)
    return d
 
 
def to_16k(wav_path: Path) -> np.ndarray:
    """Identic cu botii din test_bots.py: resample 16 kHz + AGC la 0.9."""
    with wave.open(str(wav_path), "rb") as wf:
        fs, ch = wf.getframerate(), wf.getnchannels()
        x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if fs != 16000:
        n = int(round(len(x) * 16000 / fs))
        X = np.fft.rfft(x)
        x = np.fft.irfft(X[: n // 2 + 1], n=n) * (n / len(x))
    peak = float(np.max(np.abs(x)))
    if peak > 1e-6:
        x = x / peak * 0.9
    return x.astype(np.float32)
 
 
def similarity(a: str, b: str) -> float:
    """Aceeasi logica ca validate_audio.m (Levenshtein normalizat)."""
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
 
 
class ParakeetBackend:
    name = "parakeet"
 
    def __init__(self, **_):
        import onnx_asr
 
        self.model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3")
 
    def __call__(self, audio: np.ndarray) -> str:
        return str(self.model.recognize(audio, sample_rate=16000)).strip()
 
 
class WhisperBackend:
    name = "whisper"
 
    def __init__(self, model="large-v3-turbo", lang="ro", **_):
        from faster_whisper import WhisperModel
 
        self.model = WhisperModel(model, device="cpu", compute_type="int8")
        self.lang = lang
 
    def __call__(self, audio: np.ndarray) -> str:
        segs, _ = self.model.transcribe(audio, language=self.lang, beam_size=5)
        return " ".join(s.text.strip() for s in segs).strip()
 
 
def encode_batch(jobs, snr, babble, glimpse, color, reverb, warp, comb) -> None:
    """Un singur proces Octave per combinatie. Ordinea = encode_audio.m:
    (in, out, seed, snr_db, babble_db, glimpse, noise_color, reverb, warp, total_sec, peak, comb)"""
    calls = [
        f"encode_audio('{src.as_posix()}','{dst.as_posix()}',{seed},"
        f"{snr},{babble},{glimpse},'{color}',{reverb},{warp},[],[],{comb});"
        for src, dst, seed in jobs
    ]
    cmd = f"addpath('{HERE.as_posix()}'); " + " ".join(calls)
    subprocess.run(["octave", "--quiet", "--no-gui", "--eval", cmd], check=True, timeout=900)
 
 
def est_voice_to_masker_db(snr: float, babble: float) -> float:
    """Estimare: voce(0 dB) / (zgomot de fond + murmur), puteri insumate."""
    masker = 10 ** (-snr / 10) + 10 ** (babble / 10)
    return -10 * math.log10(masker)
 
 
def floats(s: str):
    return [float(v) for v in s.split(",") if v.strip()]
 
 
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", choices=["parakeet", "whisper", "both"], default="parakeet")
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--lang", default="ro")
    ap.add_argument("--snr", default="8", help="snr_db voce/zgomot de fond (>= 4 recomandat)")
    ap.add_argument("--babble", default="-14,-12,-10", help="babble_db: murmur fata de voce")
    ap.add_argument("--glimpse", default="0,0.15")
    ap.add_argument("--colors", default="pink")
    ap.add_argument("--reverb", type=float, default=0.5, help="reverb pe murmur (vocea ramane uscata)")
    ap.add_argument("--warp", type=float, default=0.04)
    ap.add_argument("--comb", type=float, default=0.10)
    ap.add_argument("--seeds", type=int, default=1)
    ap.add_argument("--words-json", default=None)
    ap.add_argument("--allow-harsh", action="store_true", help="permite snr_db < 4")
    args = ap.parse_args()
 
    words = load_words(args.words_json)
 
    snrs = floats(args.snr)
    if not args.allow_harsh:
        dropped = [s for s in snrs if s < SNR_MIN_HUMAN]
        snrs = [s for s in snrs if s >= SNR_MIN_HUMAN]
        if dropped:
            print(f"[!] ignor snr_db {dropped} (< {SNR_MIN_HUMAN}); --allow-harsh le include.")
    if not snrs:
        raise SystemExit("Nicio valoare snr_db valida.")
 
    backends = []
    if args.backend in ("parakeet", "both"):
        backends.append(ParakeetBackend())
    if args.backend in ("whisper", "both"):
        backends.append(WhisperBackend(model=args.model, lang=args.lang))
    names = [b.name for b in backends]
 
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
 
    colors = [c.strip() for c in args.colors.split(",") if c.strip()]
    grid = list(itertools.product(colors, snrs, floats(args.babble), floats(args.glimpse)))
 
    print(f"{'color':>6} {'snr':>5} {'babble':>7} {'glimp':>6} {'~V/M dB':>8} | "
          + " ".join(f"{n[:8]:>9}" for n in names) + " | auzit (primul backend)")
 
    rows = []
    for color, snr, babble, glimpse in grid:
        tag = f"{color}_snr{snr:+g}_bab{babble:+g}_gl{glimpse:g}"
        jobs = []
        for fname, word in words.items():
            for seed in range(args.seeds):
                jobs.append((SOUNDS / fname, OUT / f"{word}_{Path(fname).stem}_{tag}_s{seed}.wav", 1000 + seed))
        encode_batch(jobs, snr, babble, glimpse, color, args.reverb, args.warp, args.comb)
 
        ok = {n: 0 for n in names}
        heard = []
        for src, dst, _ in jobs:
            expected = words[src.name]
            audio = to_16k(dst)
            for i, b in enumerate(backends):
                text = b(audio)
                good = similarity(text, expected) >= 0.80
                ok[b.name] += good
                if i == 0:
                    heard.append(f"{expected}->{text or '∅'}{' ✗AI-OK' if good else ''}")
        total = len(jobs)
        vm = est_voice_to_masker_db(snr, babble)
        print(f"{color:>6} {snr:>+5g} {babble:>+7g} {glimpse:>6g} {vm:>8.1f} | "
              + " ".join(f"{ok[n]:>4}/{total:<4}" for n in names)
              + f" | {' | '.join(heard[:6])}", flush=True)
        rows.append({"tag": tag, "color": color, "snr_db": snr, "babble_db": babble,
                     "glimpse": glimpse, "est_voice_to_masker_db": round(vm, 1), "total": total,
                     **{f"ai_ok_{n}": ok[n] for n in names}, "ai_ok_max": max(ok.values())})
 
    with open(OUT / "summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
 
    ranked = sorted(rows, key=lambda r: (r["ai_ok_max"], -r["est_voice_to_masker_db"]))
    lines = ["Clasament: mai putine reusite AI -> apoi mai confortabil pentru om (V/M estimat mai mare)", ""]
    for r in ranked:
        mark = "  <-- 0 reusite AI" if r["ai_ok_max"] == 0 else ""
        lines.append(f"AI {r['ai_ok_max']:>3}/{r['total']:<3} | V/M ~{r['est_voice_to_masker_db']:>5.1f} dB | "
                     f"{r['tag']}{mark}")
    (OUT / "summary.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n" + "\n".join(lines))
    print(f"\nAscultă: {OUT}/*.wav   |   Tabel: {OUT / 'summary.csv'}")
 
 
if __name__ == "__main__":
    main()
 