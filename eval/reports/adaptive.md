# Adaptive questioning: held-out organisations

240 held-out synthetic organisations (documents 60-299). Each simulated respondent answers truthfully from
its control states; estimates are compared with the full 48-question questionnaire. The model was fitted and
the default stopping threshold (0.18) chosen on the tuning split (documents 0-59) only; this curve was computed
afterwards for reporting and did not change the default.

| Stop at domain std | System | Questions | Readiness Spearman | Framework readiness MAE | Domain-gap kappa | Domain-gap agreement | Control kappa |
|---|---|---|---|---|---|---|---|
| 0.1 | adaptive | 41.8 (13% fewer) | 0.983 | 0.027 | 0.943 | 0.972 | 0.924 |
| 0.1 | fixed-order-matched | 41.8 (13% fewer) | 0.990 | 0.032 | 0.947 | 0.974 | 0.921 |
| 0.12 | adaptive | 38.3 (20% fewer) | 0.982 | 0.041 | 0.925 | 0.963 | 0.891 |
| 0.12 | fixed-order-matched | 38.3 (20% fewer) | 0.985 | 0.047 | 0.926 | 0.963 | 0.883 |
| 0.15 | adaptive | 30.4 (37% fewer) | 0.970 | 0.070 | 0.821 | 0.911 | 0.777 |
| 0.15 | fixed-order-matched | 30.4 (37% fewer) | 0.960 | 0.087 | 0.825 | 0.913 | 0.752 |
| 0.18 | adaptive | 24.0 (50% fewer) | 0.957 | 0.096 | 0.757 | 0.878 | 0.693 |
| 0.18 | fixed-order-matched | 24.0 (50% fewer) | 0.934 | 0.133 | 0.752 | 0.876 | 0.659 |
| 0.2 | adaptive | 16.8 (65% fewer) | 0.936 | 0.125 | 0.716 | 0.857 | 0.587 |
| 0.2 | fixed-order-matched | 16.8 (65% fewer) | 0.894 | 0.174 | 0.641 | 0.821 | 0.534 |
| 0.25 | adaptive | 9.5 (80% fewer) | 0.883 | 0.168 | 0.611 | 0.804 | 0.452 |
| 0.25 | fixed-order-matched | 9.5 (80% fewer) | 0.818 | 0.225 | 0.539 | 0.770 | 0.400 |

`fixed-order-matched` asks the same number of questions as `adaptive` for each organisation, in questionnaire order, and uses the same model for the rest.
