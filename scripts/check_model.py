"""Correct the Marian decoder start token after CTranslate2 conversion."""
import json
from pathlib import Path
import ctranslate2
import sentencepiece
from transformers import AutoConfig, MarianTokenizer

path = Path("translation_model")
original = AutoConfig.from_pretrained("shun89/opus-mt-ja-zh")
vocab = json.loads((path / "shared_vocabulary.json").read_text(encoding="utf-8"))
start_id = original.decoder_start_token_id
if start_id is None:
    raise RuntimeError("Missing decoder start token ID")
tokenizer = MarianTokenizer.from_pretrained("shun89/opus-mt-ja-zh")
start_token = tokenizer.convert_ids_to_tokens(start_id)
if not isinstance(vocab, list):
    raise RuntimeError("Expected a shared vocabulary list")
if start_id >= len(vocab):
    if start_id != len(vocab):
        raise RuntimeError("Unexpected vocabulary size")
    vocab.append(start_token)
    (path / "shared_vocabulary.json").write_text(json.dumps(vocab, ensure_ascii=False), encoding="utf-8")
elif vocab[start_id] != start_token:
    raise RuntimeError("Decoder token index mismatch")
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
