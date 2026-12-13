"""
Test du LLM local en mode API (llama-server / LM Studio) : valide les DEUX rôles
— contrainte GBNF (agentique) et vision (analyse d'image) — avant tout branchement.

Prérequis : un serveur OpenAI-compatible qui tourne, ex.
    llama-server -m UI-TARS-1.5-7B.Q4_K_M.gguf \
                 --mmproj UI-TARS-1.5-7B.mmproj-f16.gguf -c 8192 --port 8080

Usage :
    python test_local_api.py                          # texte + GBNF
    python test_local_api.py --image capture.png      # + test vision
    python test_local_api.py --url http://localhost:1234/v1 --model qwen2.5-vl-7b
"""

import argparse
from local_llm import LocalLLM, ACTION_GBNF


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8080/v1")
    p.add_argument("--model", default="UI-TARS-1.5-7B")
    p.add_argument("--key", default=None)
    p.add_argument("--image", default=None, help="Image à tester en vision (optionnel)")
    args = p.parse_args()

    import logging
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    llm = LocalLLM(mode="api", api_base=args.url, api_model=args.model,
                   api_key=args.key, multimodal=bool(args.image))
    if not llm.available:
        print("❌ LocalLLM (api) indisponible — serveur lancé ? URL correcte ?")
        return

    print("\n[1] Contrainte GBNF (le modèle DOIT rendre une action valide) :")
    prompt = ("L'utilisateur dit : « ouvre-moi le fichier rapport.pdf ». "
              "Réponds avec l'action à effectuer.\n")
    print("    →", llm.complete_json(prompt, ACTION_GBNF))

    if args.image:
        print("\n[2] Vision — description de l'image :")
        print("    →", llm.describe(args.image)[:400])
        print("\n[3] Vision — caviardage (boîtes de zones sensibles) :")
        out = llm.redact(args.image)
        print("    → image caviardée :", out)
    else:
        print("\n(pas d'--image fournie → tests vision sautés)")


if __name__ == "__main__":
    main()
