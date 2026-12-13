#!/usr/bin/env python3
"""
Diagnostic de proximité entre deux modèles (un fine-tune et sa base) — pour
évaluer le potentiel de MUTUALISATION mémoire (base partagée + deltas).

Deux modes :

  • GGUF  : structure (noms, shapes, types, tailles) + identité BYTE-À-BYTE.
      ⚠️  À manier avec prudence : deux GGUF quantifiés SÉPARÉMENT ne sont
      quasi jamais bit-identiques, MÊME sur des couches gelées (le bruit de
      quantization domine). Utile pour vérifier les shapes, PAS pour conclure
      « couche inchangée ». Pour ça → mode safetensors.

  • SAFETENSORS (fp16/bf16) : le VRAI diagnostic. Pour chaque tenseur commun :
      similarité cosinus, écart L2 relatif, fraction d'éléments identiques.
      → révèle quelles couches le fine-tune a réellement modifiées et de combien
      (structure du « task vector »), donc ce qui est partageable.

Usage :
  python model_diff.py inspect  modele.gguf
  python model_diff.py gguf      a.gguf b.gguf
  python model_diff.py st        dossier_finetune  dossier_base
"""

import sys
from pathlib import Path


# ---------------------------------------------------------------- GGUF
def _read_gguf(path):
    from gguf import GGUFReader
    r = GGUFReader(path)
    out = {}
    for t in r.tensors:
        out[t.name] = {"shape": tuple(int(x) for x in t.shape),
                       "type": str(t.tensor_type),
                       "bytes": int(t.data.nbytes),
                       "data": t.data}
    return out


def inspect_gguf(path):
    try:
        tens = _read_gguf(path)
    except ImportError:
        print("Installe le lecteur : pip install gguf"); return
    total = sum(t["bytes"] for t in tens.values())
    print(f"{Path(path).name} — {len(tens)} tenseurs, {total/1e9:.2f} Go\n")
    for name, t in list(tens.items())[:40]:
        print(f"  {name:<45} {str(t['shape']):<20} {t['type']:<10} {t['bytes']/1e6:6.1f} Mo")
    if len(tens) > 40:
        print(f"  … (+{len(tens)-40} autres)")


def compare_gguf(a, b):
    import hashlib
    try:
        ta, tb = _read_gguf(a), _read_gguf(b)
    except ImportError:
        print("Installe le lecteur : pip install gguf"); return
    common = set(ta) & set(tb)
    same_shape = ident = 0
    ident_bytes = 0
    for n in common:
        if ta[n]["shape"] != tb[n]["shape"]:
            continue
        same_shape += 1
        ha = hashlib.md5(ta[n]["data"].tobytes()).digest()
        hb = hashlib.md5(tb[n]["data"].tobytes()).digest()
        if ha == hb:
            ident += 1
            ident_bytes += ta[n]["bytes"]
    print(f"Tenseurs communs : {len(common)}  |  même shape : {same_shape}")
    print(f"BIT-identiques   : {ident} ({100*ident/max(1,same_shape):.1f} %) "
          f"→ {ident_bytes/1e9:.2f} Go partageables en RAM")
    print("⚠️  Si ~0 %, c'est probablement la quantization séparée, PAS des "
          "couches modifiées. Compare les safetensors fp16 pour conclure.")


# ---------------------------------------------------------------- SAFETENSORS
def _load_st_dir(d):
    """Charge tous les tenseurs d'un dossier de safetensors (fp16/bf16)."""
    import numpy as np
    from safetensors import safe_open
    tens = {}
    files = sorted(Path(d).glob("*.safetensors"))
    if not files:
        raise FileNotFoundError(f"Aucun .safetensors dans {d}")
    for f in files:
        with safe_open(str(f), framework="pt") as g:   # torch : gère bf16
            for k in g.keys():
                tens[k] = g.get_tensor(k)
    return tens


def compare_safetensors(dir_a, dir_b, sample_bytes=None):
    import torch
    ta = _load_st_dir(dir_a)
    tb = _load_st_dir(dir_b)
    common = sorted(set(ta) & set(tb))
    print(f"{len(common)} tenseurs communs (fine-tune vs base)\n")
    print(f"{'tenseur':<50} {'cos':>7} {'ΔL2rel':>9} {'%ident':>8}")
    changed_l2 = 0.0
    unchanged = 0
    for n in common:
        a = ta[n].float().flatten()
        b = tb[n].float().flatten()
        if a.shape != b.shape:
            print(f"  {n:<48} (shape diff)")
            continue
        cos = torch.nn.functional.cosine_similarity(a, b, dim=0).item()
        dl2 = (torch.linalg.norm(a - b) / (torch.linalg.norm(b) + 1e-8)).item()
        pid = (a == b).float().mean().item() * 100
        changed_l2 += dl2
        if dl2 < 1e-4:
            unchanged += 1
        # n'affiche que les 60 plus significatifs pour rester lisible
        print(f"  {n:<48} {cos:7.4f} {dl2:9.4f} {pid:7.1f}")
    print(f"\nCouches ~inchangées (ΔL2rel<1e-4) : {unchanged}/{len(common)} "
          f"→ candidates au PARTAGE mémoire.")
    print(f"Écart moyen ΔL2rel : {changed_l2/max(1,len(common)):.4f} "
          "(0 = identique, plus haut = fine-tune agressif).")


# ---------------------------------------------------------------- CLI
def main():
    if len(sys.argv) < 3:
        print(__doc__); return
    cmd = sys.argv[1]
    if cmd == "inspect":
        inspect_gguf(sys.argv[2])
    elif cmd == "gguf" and len(sys.argv) >= 4:
        compare_gguf(sys.argv[2], sys.argv[3])
    elif cmd == "st" and len(sys.argv) >= 4:
        compare_safetensors(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
