"""Export all-MiniLM-L6-v2 (the model behind data/embeddings.npy) to ONNX for the Vercel demo.

Needs the full local environment plus `onnx`. Writes deploy/vercel/model/{model.onnx, tokenizer.json}.
Full precision on purpose: an int8 version changed the top-10 vector results (8.2 of 10 kept on the
120 benchmark queries); this one matches the original exactly (cosine 1.0000, identical top-100).
"""
from pathlib import Path

import torch
from sentence_transformers import SentenceTransformer

OUT = Path(__file__).resolve().parent / "model"
OUT.mkdir(exist_ok=True)
st = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device="cpu")
model, tok = st[0].auto_model.eval(), st[0].tokenizer
tok.backend_tokenizer.save(str(OUT / "tokenizer.json"))


class Encoder(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, ids, mask, tt):
        return self.m(input_ids=ids, attention_mask=mask, token_type_ids=tt).last_hidden_state


enc = tok(["hello world"], return_tensors="pt")
names = ["input_ids", "attention_mask", "token_type_ids"]
torch.onnx.export(Encoder(model), tuple(enc[n] for n in names), str(OUT / "model.onnx"),
                  input_names=names, output_names=["h"], opset_version=17, dynamo=False,
                  dynamic_axes={n: {0: "b", 1: "s"} for n in names + ["h"]})
print("wrote", OUT)
