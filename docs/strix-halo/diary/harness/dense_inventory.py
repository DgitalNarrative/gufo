
import sys, json, collections
sys.path.insert(0, "<engine-tree>/tools/models/deepseek41flash")
sys.path.insert(0, "<engine-tree>/tools")
from pathlib import Path
from gguf_model import Model
from quants import nbytes
first = Path("<model-root>/DeepSeek-V4.1-Flash-1214/UD-Q2_K_XL/DeepSeek-V4.1-Flash-1214-UD-Q2_K_XL-00001-of-00007.gguf")
m = Model(first)
rows=[]; agg=collections.Counter(); names=collections.Counter()
for n,t in m.tensors.items():
    b=nbytes(t.type, t.elements)
    rows.append(dict(name=n, type=t.type_name, shape=list(t.shape), bytes=b))
    agg[t.type_name]+=b
    cat = "routed" if "_exps" in n else ("engram" if "per_layer_token_embd" in n else "dense")
    names[cat]+=b
print(json.dumps({"n_tensors":len(rows),"by_type":dict(agg),"by_cat":dict(names)}, indent=1))
out=Path("docs/strix-halo/diary/evidence/dense-tensor-inventory.json")
out.write_text(json.dumps(rows, indent=0))
dense=[r for r in rows if "_exps" not in r["name"] and "per_layer_token_embd" not in r["name"]]
dtype={}
for r in dense: dtype.setdefault(r["type"],[]).append(r)
for ty,lst in dtype.items():
    lst.sort(key=lambda r:-r["bytes"]); print(ty, len(lst), round(sum(x["bytes"] for x in lst)/1e9,3),"GB", lst[0]["name"], lst[0]["shape"])
print([ (r["name"],r["type"],round(r["bytes"]/1e9,3)) for r in dense if r["type"] in ("Q8_0","Q6_K")][:8])
