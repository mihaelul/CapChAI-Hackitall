import asyncio
import base64
import io
import tempfile
import wave
from pathlib import Path
import gc
import numpy as np
from faster_whisper import WhisperModel
from playwright.async_api import async_playwright

# Căile către folderul extension de pe Desktop și pagina demo.html
BASE_DIR = Path(__file__).resolve().parent
EXT_PATH = (BASE_DIR / "extension").resolve()
DEMO_URL = (EXT_PATH / "demo.html").as_uri()

LANGUAGE = "ro"

def transcribe_wav_bytes(model: WhisperModel, wav_bytes: bytes) -> str:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        fs_in = wf.getframerate()
        n_channels = wf.getnchannels()
        raw_pcm = wf.readframes(wf.getnframes())

    audio = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        audio = audio.reshape(-1, n_channels).mean(axis=1)

    # Anti-aliasing + resampling la 16 kHz (taie exact banda > 8 kHz a barierei Nyquist)
    if fs_in != 16000:
        n_16k = int(round(len(audio) * 16000 / fs_in))
        spec = np.fft.rfft(audio)
        spec_16k = spec[: n_16k // 2 + 1]
        audio = np.fft.irfft(spec_16k, n=n_16k) * (n_16k / len(audio))

    segments, _ = model.transcribe(audio.astype(np.float32), language=LANGUAGE, beam_size=5)
    return " ".join(seg.text.strip() for seg in segments).strip()

async def run_bot_scenario(bot_name: str, use_ai_decoder: bool, whisper_model: WhisperModel):
    print(f"\n=== Pornire test: {bot_name} ===")

    # Chromium trebuie pornit cu persistent_context ca să încarce extensia unpacked
    user_data_dir = tempfile.mkdtemp(prefix="pw_ext_")
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir,
            headless=False,  # Extensiile Chrome necesită modul cu fereastră vizibilă
            args=[
                f"--disable-extensions-except={EXT_PATH}",
                f"--load-extension={EXT_PATH}",
            ],
        )

        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(DEMO_URL)

        # 1. Botul trimite formularul de pe demo.html pentru a declanșa poarta de verificare
        await page.click("#vault-form button[type='submit']")

        # 2. Așteaptă apariția ferestrei modale (Playwright pătrunde automat în Shadow DOM)
        await page.wait_for_selector("#bm-mode-audio", timeout=5000)
        await page.click("#bm-mode-audio")

        # 3. Așteaptă ca serverul Octave să genereze și să încarce sunetul în <audio>
        await page.wait_for_function(
            """() => {
                const host = document.querySelector('#bucla-2080-gate');
                const audio = host?.shadowRoot?.querySelector('#bm-audio-player');
                return audio && audio.src && audio.src.startsWith('blob:');
            }""",
            timeout=15000,
        )

        # 4. Extrage fișierul .wav codificat direct din blob-ul elementului <audio>
        audio_b64 = await page.evaluate(
            """async () => {
                const host = document.querySelector('#bucla-2080-gate');
                const audio = host.shadowRoot.querySelector('#bm-audio-player');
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

        if use_ai_decoder:
            decoded_text = transcribe_wav_bytes(whisper_model, wav_bytes)
            print(f"[{bot_name}] Whisper (16 kHz) a auzit: '{decoded_text}'")
        else:
            decoded_text = "nu aud nimic din cauza zgomotului"
            print(f"[{bot_name}] Trimite text ghicit: '{decoded_text}'")

        # 5. Completează răspunsul și apasă butonul de verificare
        await page.fill("#bm-audio-input", decoded_text)
        await page.click("#bm-audio-submit")

        # 6. Citește verdictul returnat de serverul Octave
        verdict_el = page.locator("#bm-verdict")
        await verdict_el.wait_for(state="visible", timeout=10000)
        verdict_attr = await verdict_el.get_attribute("data-verdict")
        score_text = await page.locator("#bm-verdict-score").inner_text()
        reasons_text = await page.locator("#bm-verdict-reasons").inner_text()

        print(f"[{bot_name}] VERDICT SERVER: {verdict_attr.upper()} ({score_text})")
        print(f"[{bot_name}] Detalii: {reasons_text}")

        await asyncio.sleep(2.5)
        await context.close()


async def main():
    # 1. Bot simplu (fără AI) -> trebuie blocat
    dummy_model = WhisperModel("tiny", device="cpu", compute_type="int8")
    await run_bot_scenario("Bot Clasic (fără AI)", use_ai_decoder=False, whisper_model=dummy_model)
    del dummy_model
    gc.collect()

    # 2. Whisper large-v3-turbo (cel mai bun raport viteză/acuratețe)
    print("\nSe descarcă / încarcă Whisper large-v3-turbo...")
    turbo_model = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")
    await run_bot_scenario("Agent AI — Whisper large-v3-turbo", use_ai_decoder=True, whisper_model=turbo_model)
    del turbo_model
    gc.collect()

    # 3. Whisper large-v3 (cel mai mare și precis model open-source multilingv)
    print("\nSe descarcă / încarcă Whisper large-v3...")
    large_model = WhisperModel("large-v3", device="cpu", compute_type="int8")
    await run_bot_scenario("Agent AI — Whisper large-v3", use_ai_decoder=True, whisper_model=large_model)

if __name__ == "__main__":
    asyncio.run(main())