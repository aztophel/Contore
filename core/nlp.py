from __future__ import annotations

import asyncio
import random
import threading
import time

CLASSIFIER_MODEL = "bhadresh-savani/bert-base-go-emotion"
SPACY_MODEL = "en_core_web_md"
TOKENIZER_KWARGS = {"padding": True, "truncation": True, "max_length": 128}

_classifier = None
_nlp = None
_classifier_lock = threading.Lock()
_nlp_lock = threading.Lock()


def get_classifier():
    global _classifier
    if _classifier is None:
        with _classifier_lock:
            if _classifier is None:
                from transformers import pipeline
                _classifier = pipeline("sentiment-analysis", model=CLASSIFIER_MODEL, top_k=None)
    return _classifier


def get_nlp():
    global _nlp
    if _nlp is None:
        with _nlp_lock:
            if _nlp is None:
                from spacy import load as load_spacy_model
                _nlp = load_spacy_model(SPACY_MODEL)
    return _nlp


async def classify(text: str) -> list[dict]:
    def _run():
        return get_classifier()(text, **TOKENIZER_KWARGS)[0]
    return await asyncio.to_thread(_run)


async def parse(text: str):
    def _run():
        return get_nlp()(text)
    return await asyncio.to_thread(_run)


def start_warm_up() -> None:
    def _run():
        for label, loader in (("sentiment classifier", get_classifier), ("spaCy model", get_nlp)):
            started = time.perf_counter()
            try:
                loader()
            except Exception as e:
                print(f"[nlp] couldn't pre-load {label}: {type(e).__name__}: {e}")
            else:
                print(f"[nlp] {label} ready in {time.perf_counter() - started:.1f}s")

    threading.Thread(target=_run, name="nlp-warm-up", daemon=True).start()


def exp_falloff_choice(options, falloff_rate: float = 2):
    weights = [1 / (falloff_rate ** i) for i in range(len(options))]
    total = sum(weights)
    return random.choices(options, weights=[w / total for w in weights], k=1)[0]
