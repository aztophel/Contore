from __future__ import annotations

import spacy
from transformers import pipeline

_classifier = None
_nlp = None
TOKENIZER_KWARGS = {"padding": True, "truncation": True, "max_length": 128}


def get_classifier():
    global _classifier
    if _classifier is None:
        _classifier = pipeline("sentiment-analysis", model="bhadresh-savani/bert-base-go-emotion", top_k=None)
    return _classifier


def get_nlp():
    global _nlp
    if _nlp is None:
        _nlp = spacy.load("en_core_web_md")
    return _nlp
