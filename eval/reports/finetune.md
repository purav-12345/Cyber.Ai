# Fine-tuned grader (Qwen2.5-0.5B + LoRA)

Training examples: 1123 ({'template': 819, 'teacher': 304}); validation 59. Teacher examples generated: 384, kept after the blind re-grade: 318.

## Held-out hand-written answers

| Model | Accuracy | Accuracy, bare label accepted | Macro F1 | Cohen's kappa | Maturity error | Valid output | Follow-up question | Median s/answer | p95 | File | Memory |
|---|---|---|---|---|---|---|---|---|---|---|---|
| production-1.5b | 90.7% | 90.7% | 0.869 | 0.866 | 0.68 | 100.0% | 0.0% | 2.24 | 2.94 | 1066 MB | 1771 MB |
| teacher-7b | 88.1% | 88.1% | 0.869 | 0.831 | 0.38 | 100.0% | 0.0% | 7.74 | 9.91 | 7616 MB | 7589 MB |
| base-0.5b | 0.0% | 23.7% | 0.000 | 0.000 | n/a | 0.0% | 0.0% | 0.43 | 0.89 | n/a MB | n/a MB |
| finetuned-0.5b | 81.4% | 81.4% | 0.762 | 0.729 | 0.63 | 100.0% | 46.6% | 1.72 | 2.83 | n/a MB | n/a MB |

finetuned-0.5b: of the 65 answers it graded below yes, 52.3% got a gap and 52.3% a follow-up question.

Training: 71 steps, 8,798,208 trainable parameters (LoRA), 1.1 h on CPU; validation loss 1.380 -> 0.481.
