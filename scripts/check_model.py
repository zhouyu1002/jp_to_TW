"""Export the original Marian model to CPU ONNX graphs."""
import json
from pathlib import Path
import torch
from transformers import MarianMTModel, MarianTokenizer

MODEL = "shun89/opus-mt-ja-zh"
OUT = Path("translation_model")
OUT.mkdir(exist_ok=True)
torch.set_num_threads(2)
tokenizer = MarianTokenizer.from_pretrained(MODEL)
model = MarianMTModel.from_pretrained(MODEL, attn_implementation="eager").eval()
tokenizer.save_vocabulary(str(OUT))
(OUT / "vocab.json").write_text(json.dumps(tokenizer.get_vocab(), ensure_ascii=False), encoding="utf-8")
(OUT / "tokens.json").write_text(json.dumps({
    "start": model.config.decoder_start_token_id,
    "eos": model.config.eos_token_id,
    "unk": tokenizer.unk_token_id,
}), encoding="utf-8")


class Encoder(torch.nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder

    def forward(self, input_ids, attention_mask):
        return self.encoder(input_ids=input_ids, attention_mask=attention_mask,
                            return_dict=False)[0]


class Decoder(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.decoder = model.model.decoder
        self.projection = model.lm_head
        self.register_buffer("bias", model.final_logits_bias)

    def forward(self, decoder_ids, encoder_hidden, attention_mask):
        hidden = self.decoder(input_ids=decoder_ids, encoder_hidden_states=encoder_hidden,
                              encoder_attention_mask=attention_mask, use_cache=False,
                              return_dict=False)[0]
        return self.projection(hidden[:, -1, :]) + self.bias


encoded = tokenizer("カードを引きます。", return_tensors="pt")
source = encoded["input_ids"]
mask = encoded["attention_mask"]
decoder_ids = torch.tensor([[model.config.decoder_start_token_id, 10, 20]], dtype=torch.long)
with torch.no_grad():
    encoder = Encoder(model.model.encoder).eval()
    hidden = encoder(source, mask)
    torch.onnx.export(encoder, (source, mask), str(OUT / "encoder-float.onnx"),
        input_names=["input_ids", "attention_mask"], output_names=["encoder_hidden"],
        dynamic_axes={"input_ids": {0: "batch", 1: "source_length"},
                      "attention_mask": {0: "batch", 1: "source_length"},
                      "encoder_hidden": {0: "batch", 1: "source_length"}},
        opset_version=17, do_constant_folding=True)
    torch.onnx.export(Decoder(model).eval(), (decoder_ids, hidden, mask),
        str(OUT / "decoder-float.onnx"),
        input_names=["decoder_ids", "encoder_hidden", "attention_mask"], output_names=["logits"],
        dynamic_axes={"decoder_ids": {0: "batch", 1: "target_length"},
                      "encoder_hidden": {0: "batch", 1: "source_length"},
                      "attention_mask": {0: "batch", 1: "source_length"},
                      "logits": {0: "batch"}},
        opset_version=17, do_constant_folding=True)

from onnxruntime.quantization import quantize_dynamic, QuantType
for name in ("encoder", "decoder"):
    quantize_dynamic(str(OUT / f"{name}-float.onnx"), str(OUT / f"{name}.onnx"),
                     weight_type=QuantType.QInt8, op_types_to_quantize=["MatMul", "Gemm"])
    (OUT / f"{name}-float.onnx").unlink()
print("ONNX export complete")
