#!/usr/bin/env python3
"""Test headless de ClaudeLLM (Agent SDK, forfait Max) — sans micro ni TTS.

Valide : import du SDK, init du client, auth (compte Max via Google), streaming.
Usage : python test_claude_llm.py
"""
import sys
from voice_agent import ClaudeLLM


def main():
    print("Init de Claude (Agent SDK)…")
    llm = ClaudeLLM()

    prompt = "Bonjour ! Présente-toi en une phrase, puis dis-moi l'heure qu'il serait idéale pour un café."
    print(f"\n>>> Utilisateur : {prompt}\n")
    print("<<< Claude (phrase par phrase) :")
    for sentence in llm.stream(prompt):
        print(f"   • {sentence}")

    print("\n--- 2e tour (le contexte doit être conservé) ---")
    prompt2 = "Et pourquoi cette heure-là ?"
    print(f"\n>>> Utilisateur : {prompt2}\n")
    print("<<< Claude :")
    for sentence in llm.stream(prompt2):
        print(f"   • {sentence}")

    print("\n✅ Test terminé.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n❌ Échec : {e}", file=sys.stderr)
        sys.exit(1)
