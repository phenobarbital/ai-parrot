---
kind: inline
jira_key: null
fetched_at: 2026-12-11T19:30:12Z
summary_oneline: "Amazon Bedrock fixes (Converse + Mantle): tool-loop round limit, botocore 1.41.5 key auth, promptCaching rejected by Nova, live E2E"
---

amazon-bedrock-fixes -- He encontrado algunos errores de ejecucion de Amazon Bedrock (y que afectan a Mantle/Converse) que deberíamos implementar: uno de ellos es el max_iterations que ya tiene GoogleGenAIClient para evitar que un tool call se vaya al infinito "  - q03 (pasos de canje de la promo de fiestas): sin caché, Nova entró en un bucle de unas 100 llamadas a pageindex_read_segments con un doc_id que no existe en ese árbol y se cortó a los 240 s. Gemini sí se recupera de ese error." - 3. Con un botocore nuevo (1.41.5) falla la autenticación por llave: _StaticBedrockTokenProvider.load_token() no acepta el argumento signing_name. Se arregla con un cambio de una línea.
4. prompt_cache además agrega additionalModelRequestFields.promptCaching, y Nova lo rechaza. Estos cambios incluyen un live end-to-end test contra Nova, Nova 2 y Nova Lite para determinar si los cambios son consistentes (agente recuperandose de un max_iterations, soporte a nueva version de botocore, no error, soporte a prompt_cache y control correcto del tool execution
