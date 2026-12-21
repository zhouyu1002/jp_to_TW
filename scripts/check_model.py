"""Compare original and converted model output during the build."""
import json
from pathlib import Path
import ctranslate2
from transformers import MarianMTModel, MarianTokenizer

path = Path("translation_model")
tokenizer = MarianTokenizer.from_pretrained("shun89/opus-mt-ja-zh")
original = MarianMTModel.from_pretrained("shun89/opus-mt-ja-zh")
translator = ctranslate2.Translator(str(path), device="cpu", compute_type="int8")
vocab = json.loads((path / "shared_vocabulary.json").read_text(encoding="utf-8"))
print("CT2 config:", ascii(json.loads((path / "config.json").read_text(encoding="utf-8"))))
print("HF decoder start:", original.config.decoder_start_token_id,
      "pad:", original.config.pad_token_id, "eos:", original.config.eos_token_id)
for text in ["ありがとうございます。", "カードを引きます。", "今日はいい天気です。"]:
    encoded = tokenizer(text, return_tensors="pt")
    tokens = tokenizer.convert_ids_to_tokens(encoded["input_ids"][0].tolist())
    print("Source:", ascii(text), "tokens:", ascii(tokens))
    print("HF ids:", tokenizer.convert_tokens_to_ids(tokens),
          "CT2 ids:", [vocab.index(t) if t in vocab else -1 for t in tokens])
    with __import__("torch").no_grad():
        generated = original.generate(**encoded, max_new_tokens=48)
    with tokenizer.as_target_tokenizer():
        decoded = tokenizer.batch_decode(generated, skip_special_tokens=True)[0]
    hyp = translator.translate_batch([tokens], beam_size=1)[0].hypotheses[0]
    print("Original:", ascii(decoded), "CT2:", ascii(hyp))
