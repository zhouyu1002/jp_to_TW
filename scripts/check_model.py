"""Compare the converted model with its original tokenizer in CI."""
import json
from pathlib import Path
import ctranslate2
import sentencepiece
from transformers import MarianTokenizer

model = Path("translation_model")
tokenizer = MarianTokenizer.from_pretrained("shun89/opus-mt-ja-zh")
source = sentencepiece.SentencePieceProcessor(model_file=str(model / "source.spm"))
translator = ctranslate2.Translator(str(model), device="cpu", compute_type="int8")
text = "ありがとうございます。"
ids = tokenizer.encode(text)
tokens = tokenizer.convert_ids_to_tokens(ids)
raw = source.encode(text, out_type=str) + ["</s>"]
print("Files:", sorted(p.name for p in model.iterdir()))
print("Tokenizer tokens:", ascii(tokens))
print("SentencePiece tokens:", ascii(raw))
for label, inp in [("tokenizer", tokens), ("raw", raw)]:
    hyp = translator.translate_batch([inp], beam_size=1)[0].hypotheses[0]
    with tokenizer.as_target_tokenizer():
        decoded = tokenizer.decode(tokenizer.convert_tokens_to_ids(hyp), skip_special_tokens=True)
    print(label, "hypothesis:", ascii(hyp), "decoded:", ascii(decoded))
