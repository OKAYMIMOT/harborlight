"""Permanent CI regression guard for the 119-case Harborlight Voice NLU Training Corpus."""
from __future__ import annotations

from scripts.train_voice_nlu import run_benchmark


def test_voice_nlu_training_corpus_100_percent() -> None:
    passed, total, failures = run_benchmark()
    assert not failures, f"Voice NLU training benchmark failed ({passed}/{total}):\n" + "\n".join(failures)
