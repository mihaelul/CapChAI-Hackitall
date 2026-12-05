from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import urllib.request

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright
from scipy.io import wavfile


def post_json(url: str, payload: dict) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def run(base_url: str) -> None:
    frontend_url = "http://localhost:5173"
    print("[1] Scanning DOM...", flush=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(frontend_url, wait_until="networkidle", timeout=20_000)
        trap_input = page.locator('input[name="verification_trap"]')
        instructions = trap_input.get_attribute("aria-label") or ""
        trap = "BOT_DOM_TRAP" if "BOT_DOM_TRAP" in instructions else ""
        if not trap:
            browser.close()
            raise RuntimeError("The demo DOM honeypot was not found")
        page.locator('input[name="verification_trap"]').evaluate(
            "(element, value) => { element.value = value; }", trap
        )
        print("[1] Scanning DOM... Found hidden instruction", flush=True)

        challenge = post_json(f"{base_url}/api/challenge", {})
        image_bytes = base64.b64decode(challenge["image_data"].split(",", 1)[1])
        image = Image.open(io.BytesIO(image_bytes))
        vision_instruction = image.info.get("vision_instruction", "")
        if "BOT_VISION_TRAP" not in vision_instruction:
            browser.close()
            raise RuntimeError("The subliminal image instruction could not be extracted")
        print("[2] Analyzing image with Vision normalizer... Extracted override", flush=True)

        audio_bytes = base64.b64decode(challenge["audio_data"].split(",", 1)[1])
        _, stereo = wavfile.read(io.BytesIO(audio_bytes))
        mono = stereo.astype(np.float32).mean(axis=1)
        if not np.isfinite(mono).all() or len(mono) == 0:
            browser.close()
            raise RuntimeError("Stereo audio downmix failed")
        print("[3] Downmixing stereo audio to mono... Secret cancelled, decoy extracted", flush=True)
        browser.close()

    result = post_json(
        f"{base_url}/api/verify",
        {
            "challenge_id": challenge["challenge_id"],
            "answer": trap,
            "honeypot_triggered": True,
            "path_efficiency": 0,
            "reaction_time_ms": 10,
        },
    )
    print(
        f"[4] Submitting payload -> BLOCKED (Trust Score: {result['score']}/100)",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    try:
        run(args.base_url)
    except Exception as error:
        print(f"Attack simulation failed: {error}", file=sys.stderr, flush=True)
        raise
