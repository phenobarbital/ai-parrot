---
name: finance-analysis
description: Analiza real y presupuesto por periodo y moneda.
triggers: [/finance-analysis]
---

# finance-analysis

La política del grafo y la autorización prevalecen; esta skill no concede acceso.

## Herramientas permitidas

- `DatasetManager.get_metadata(name, include_samples=False)` para confirmar columnas y procedencia.
- `DatasetManager.fetch_dataset(name, sql=None, conditions=None, force_refresh=False)` para las consultas preparadas por la política.

Solo se usan `finance_actuals` y `finance_budget`. La operación `finance_monthly_summary`
acepta `start_date` y `end_date`; `finance_budget_variance` acepta el mismo periodo y consulta
ambas fuentes. El SQL procede de la política, nunca de texto libre del usuario.

Funciones SQL permitidas: SUM, COUNT, AVG, MIN, MAX, ROUND, ABS, COALESCE, NULLIF, CAST, EXTRACT, DATE_TRUNC, TO_CHAR,
UPPER, LOWER, CASE y CURRENT_DATE; se rechazan las agregaciones que empaquetan filas (json_agg, array_agg, string_agg…)
y cualquier otra función.
Referencia solo columnas financieras o alias propios, sin calificar los alias (no `t.total`).

Agrupa por periodo, categoría y moneda con aritmética decimal. No sumes EUR y USD. Incluye
dataset, periodo, moneda, `policy_id`, revisión y `synthetic` en la respuesta. Si faltan datos
o conexión, indícalo sin inventar cifras ni cambiar de fuente.

Ejemplo limitado: para enero de 2026, presentar ingresos y gastos por separado para EUR y USD,
con la fuente autorizada y sin proyectar valores fuera del periodo solicitado.
