import time
import numpy as np
from faster_whisper import WhisperModel

SR = 16000
DUR = 5.0  # seconds of audio per test clip

def make_audio(seconds=DUR):
    # Signal type "parole" : bruit filtre + modulation, pour charger le decodeur
    n = int(seconds * SR)
    rng = np.random.default_rng(0)
    noise = rng.standard_normal(n).astype(np.float32)
    t = np.arange(n) / SR
    env = 0.5 * (1 + np.sin(2 * np.pi * 4 * t))  # modulation ~4 Hz (rythme syllabique)
    formant = np.sin(2 * np.pi * 180 * t) + 0.5 * np.sin(2 * np.pi * 550 * t)
    sig = (0.3 * noise * env + 0.4 * formant * env).astype(np.float32)
    return sig / (np.max(np.abs(sig)) + 1e-6)

def bench(model_size, audio, runs=3):
    t0 = time.perf_counter()
    model = WhisperModel(model_size, device="cpu", compute_type="int8", cpu_threads=4)
    load = time.perf_counter() - t0

    # warmup
    segs, _ = model.transcribe(audio, language="fr", beam_size=1)
    list(segs)

    times = []
    for _ in range(runs):
        t1 = time.perf_counter()
        segs, _ = model.transcribe(audio, language="fr", beam_size=1)
        list(segs)
        times.append(time.perf_counter() - t1)
    avg = sum(times) / len(times)
    rtf = avg / DUR
    return load, avg, rtf

def main():
    audio = make_audio()
    print(f"Audio de test : {DUR:.0f}s a {SR} Hz\n")
    print(f"{'modele':8} {'chargement':>11} {'transcription':>14} {'RTF':>7}")
    for size in ["tiny", "base", "small"]:
        try:
            load, avg, rtf = bench(size, audio)
            verdict = "temps reel OK" if rtf < 1 else "trop lent"
            print(f"{size:8} {load:9.2f}s  {avg:11.2f}s  {rtf:6.2f}  -> {verdict}")
        except Exception as e:
            print(f"{size:8} erreur: {e}")

if __name__ == "__main__":
    main()
