---
id: MES-sleep-duration-and-stages
status: validated
construct: sleep_duration_and_estimated_stages
---

# Паспорт метрики / Measurement Passport: Sleep duration & wearable stages / Сон и фазы сна

- **Status:** validated
- **Constructs:** sleep duration; sleep staging; deep sleep; REM sleep; polysomnography; сон; длительность сна; фазы сна; глубокий сон
- **Statement:** Consumer wearables estimate total sleep duration from movement and optical PPG more reliably than individual sleep stages (light, deep, REM) against clinical polysomnography. Носимые устройства оценивают общую длительность сна точнее, чем отдельные фазы сна (глубокий, REM).
- **Limitations:** Merged light+REM buckets cannot isolate true REM duration; missing nights must remain empty (`missing != 0`), and separate wearable devices should never be blended into one personal corridor.
