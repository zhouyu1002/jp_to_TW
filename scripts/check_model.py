"""Correct the Marian decoder start token after CTranslate2 conversion."""
import json
from pathlib import Path
import ctranslate2
import sentencepiece
from transformers import AutoConfig

path = Path("translation_model")
original = AutoConfig.from_pretrained("shun89/opus-mt-ja-zh")
vocab = json.loads((path / "shared_vocabulary.json").read_text(encoding="utf-8"))
start_id = original.decoder_start_token_id
if start_id is None:
    raise RuntimeError("Missing decoder start token ID")
if isinstance(vocab, list):
    start_token = vocab[start_id]
else:
    start_token = next(token for token, index in vocab.items() if index == start_id)
config_path = path / "config.json"
config = json.loads(config_path.read_text(encoding="utf-8"))
print("Decoder start:", ascii(config.get("decoder_start_token")), "->", ascii(start_token))
config["decoder_start_token"] = start_token
config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

source = sentencepiece.SentencePieceProcessor(model_file=str(path / "source.spm"))
target = sentencepiece.SentencePieceProcessor(model_file=str(path / "target.spm"))
translator = ctranslate2.Translator(str(path), device="cpu", compute_type="int8")
tokens = source.encode("カードを引きます。", out_type=str) + ["</s>"]
hyp = translator.translate_batch([tokens], beam_size=1)[0].hypotheses[0]
result = target.decode([p for p in hyp if p not in ("</s>", "<pad>")])
print("Translation sample:", ascii(result))
if not any("\u4e00" <= c <= "\u9fff" for c in result):
    raise RuntimeError("Converted model did not produce Chinese")
