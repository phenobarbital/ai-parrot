---
name: labor-management
description: Consulta contratos, jornada, vacaciones y ausencias ficticios.
triggers: [/labor-management]
---

# labor-management

La política del grafo y la autorización prevalecen; esta skill no concede acceso.

## Herramienta permitida

`DemoWorkforceToolkit.labor_records(employee_id, record_kind, start_date=None, end_date=None)`.

`employee_id` usa formato `E000`; `record_kind` es exactamente `contracts`, `time_entries`,
`leave_balances` o `absences`; las fechas opcionales son ISO y deben estar ordenadas. Solo se
consulta al propio empleado o a un rol `hr_reader`, según la política ya autorizada.

Incluye tipo, periodo, `source=demo_workforce`, `synthetic=true`, `policy_id` y revisión. Estos
registros son ficticios e informativos: no ofrecen asesoría legal, modifican contratos ni
aprueban solicitudes. Si faltan datos, indícalo sin inventarlos ni cambiar de fuente.
