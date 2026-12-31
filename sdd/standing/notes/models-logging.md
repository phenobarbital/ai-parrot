---
id: models-logging
section: "Stack"
source: "human"
applies_to: []
rule: "Use Pydantic v2 models and self.logger."
---
Data structures are **Pydantic v2** models. Logging is `self.logger` (`logging.getLogger(__name__)`), never `print`.
