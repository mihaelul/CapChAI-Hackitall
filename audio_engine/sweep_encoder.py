"""Calibrare Audio CAPTCHA Anti-AI — doar in plaja inteligibila pentru om.
 
Pentru fiecare combinatie (snr_db, babble_db, glimpse, color) codifica cuvintele tale,
le da la Parakeet si/sau Whisper si scrie:
  out_sweep/*.wav      nume clare, ca sa le poti asculta
  out_sweep/summary.csv  o linie per combinatie (usor de comparat in Excel)
  out_sweep/summary.txt  clasament: intai cele mai putine reusite AI, apoi cele mai
                         confortabile pentru om (SNR estimat voce/masca mai mare)
 
Exemple:
  python sweep_encoder.py --backend parakeet
  python sweep_encoder.py --backend both --snr 6,10 --babble -9,-6,-3 --glimpse 0,0.15
  python sweep_encoder.py --backend both --words-json my_words.json   # toate cele 20 de cuvinte
 
my_words.json = {"nume_fisier.wav": "cuvant", ...}  (in audio_engine/sounds/)
"""
import argparse
import csv
import itertools
import json
import math
import re
import shutil
import subprocess
import unicodedata
import wave
from pathlib import Path
 
import numpy as np
 
HERE = Path(__file__).resolve().parent
SOUNDS = HERE / "sounds"
OUT = HERE / "out_sweep"
DEFAULT_WORDS = {
    "mesaj_secret1.wav": "scaun",
    "mesaj_secret2.wav": "dulap",
    "mesaj_secret3.wav": "caiet",
    "mesaj_secret4.wav": "birou",
    "mesaj_secret5.wav": "avion",
    "mesaj_secret6.wav": "borcan",
    "mesaj_secret7.wav": "tractor",
    "mesaj_secret8.wav": "telefon",
    "mesaj_secret9.wav": "monitor",
    "mesaj_secret10.wav": "canapea",
    "mesaj_secret11.wav": "robinet",
    "mesaj_secret12.wav": "semafor",
    "mesaj_secret13.wav": "buzunar",
    "mesaj_secret14.wav": "portofel",
    "mesaj_secret15.wav": "calendar",
}
 
# plaja REALISTA pentru om (SNR pozitiv al vocii fata de zgomot)
SNR_MIN_HUMAN = 4.0
 
 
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
 
 
def encode_batch(jobs, snr, babble, glimpse, color, reverb, warp) -> None:
    """Un singur proces Octave per combinatie. Ordinea argumentelor = encode_audio.m"""
    calls = [
        f"encode_audio('{src.as_posix()}','{dst.as_posix()}',{seed},"
        f"{snr},{babble},{glimpse},'{color}',{reverb},{warp});"
        for src, dst, seed in jobs
    ]
    cmd = f"addpath('{HERE.as_posix()}'); " + " ".join(calls)
    subprocess.run(["octave", "--quiet", "--no-gui", "--eval", cmd], check=True, timeout=600)
 
 
def est_voice_to_masker_db(snr: float, babble: float) -> float:
    """Estimare grosiera (pesimista: distractorii se suprapun complet cu vocea):
    voce / (pat + 2 distractori), toate relative la voce = 0 dB."""
    masker = 10 ** (-snr / 10) + 2 * 10 ** (babble / 10)
    return -10 * math.log10(masker)
 
 
def floats(s: str):
    return [float(v) for v in s.split(",") if v.strip()]
 
 
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", choices=["parakeet", "whisper", "both"], default="both")
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--lang", default="ro")
    ap.add_argument("--snr", default="6,10", help="snr_db voce/zgomot de fond (>= 4 recomandat)")
    ap.add_argument("--babble", default="-9,-6,-3", help="babble_db: distractori fata de voce")
    ap.add_argument("--glimpse", default="0,0.15")
    ap.add_argument("--colors", default="pink")
    ap.add_argument("--reverb", type=float, default=0.25)
    ap.add_argument("--warp", type=float, default=0.04)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--words-json", default=None)
    ap.add_argument("--allow-harsh", action="store_true", help="permite snr_db < 4")
    args = ap.parse_args()
 
    words = DEFAULT_WORDS
    if args.words_json:
        words = json.loads(Path(args.words_json).read_text(encoding="utf-8"))
 
    snrs = floats(args.snr)
    if not args.allow_harsh:
        dropped = [s for s in snrs if s < SNR_MIN_HUMAN]
        snrs = [s for s in snrs if s >= SNR_MIN_HUMAN]
        if dropped:
            print(f"[!] ignor snr_db {dropped} (< {SNR_MIN_HUMAN}: prea zgomotos pentru om). "
                  f"Foloseste --allow-harsh ca sa le incluzi.")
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
        tag = f"{color}_snr{snr:+g}_bab{babble:+g}_gl{glimpse:g}_rv{args.reverb:g}"
        jobs = []
        for fname, word in words.items():
            src = SOUNDS / fname
            if not src.exists():
                continue
            for seed in range(args.seeds):
                jobs.append((src, OUT / f"{word}_{tag}_s{seed}.wav", 1000 + seed))
        if not jobs:
            raise SystemExit(f"Nu am gasit fisiere in {SOUNDS}")
        encode_batch(jobs, snr, babble, glimpse, color, args.reverb, args.warp)
 
        word_of = {Path(f).name: w for f, w in words.items()}
        ok = {n: 0 for n in names}
        heard = []
        for src, dst, _ in jobs:
            expected = word_of[src.name]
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
                     "glimpse": glimpse, "reverb": args.reverb, "est_voice_to_masker_db": round(vm, 1),
                     "total": total, **{f"ai_ok_{n}": ok[n] for n in names},
                     "ai_ok_max": max(ok.values())})
 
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
    print("Alege combinatia cu AI minim si V/M cel mai mare, apoi pune-o ca default in encode_audio.m.")
 
 
if __name__ == "__main__":
    main()
 